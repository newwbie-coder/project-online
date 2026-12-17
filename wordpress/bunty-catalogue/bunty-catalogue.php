<?php
/**
 * Plugin Name: Bunty Catalogue Mode
 * Description: Private, link-only catalogue for WooCommerce block themes. WhatsApp enquiries, optional cart, checkout locked, hidden from search engines.
 * Version: 1.6.1
 * Author: Bunty Integration
 * Requires Plugins: woocommerce
 */

if (!defined('ABSPATH')) {
    exit;
}

final class Bunty_Catalogue_Mode {
    const DEFAULT_WHATSAPP = '918110000624';
    const COOKIE = 'bunty_access';
    const COOKIE_DAYS = 180;

    public static function init(): void {
        add_action('init', [__CLASS__, 'register_shortcodes']);
        add_action('wp_enqueue_scripts', [__CLASS__, 'assets']);
        add_filter('woocommerce_is_purchasable', [__CLASS__, 'maybe_disable_purchase'], 10, 2);
        add_action('template_redirect', [__CLASS__, 'gate_private'], 0);
        add_action('template_redirect', [__CLASS__, 'block_checkout_cart'], 1);
        add_action('wp_footer', [__CLASS__, 'floating_whatsapp']);
        add_action('admin_menu', [__CLASS__, 'settings_page']);
        add_action('admin_init', [__CLASS__, 'register_settings']);
        add_action('rest_api_init', [__CLASS__, 'register_settings']);
        add_action('wp_ajax_nopriv_bunty_register', [__CLASS__, 'register_visitor']);
        add_action('wp_ajax_bunty_register', [__CLASS__, 'register_visitor']);

        // A link can be limited to some catalogues (WooCommerce categories).
        add_action('pre_get_posts', [__CLASS__, 'restrict_query']);
        add_filter('get_terms_args', [__CLASS__, 'restrict_terms_args'], 10, 2);
        add_action('template_redirect', [__CLASS__, 'restrict_single'], 2);

        // Hidden from search engines.
        add_filter('wp_robots', [__CLASS__, 'robots_noindex'], 99);
        add_filter('robots_txt', [__CLASS__, 'robots_txt'], 99, 2);
        add_action('send_headers', [__CLASS__, 'robots_header']);

        // Keep the REST API closed to people without a catalogue link.
        add_filter('rest_pre_dispatch', [__CLASS__, 'gate_rest'], 1, 3);

        // Block themes (WooCommerce product blocks).
        add_filter('render_block_woocommerce/product-button', [__CLASS__, 'block_loop_button'], 10, 3);
        add_filter('render_block_woocommerce/add-to-cart-form', [__CLASS__, 'block_single_box'], 10, 3);

        // Classic themes (shortcode templates).
        add_action('woocommerce_after_shop_loop_item', [__CLASS__, 'loop_enquire_button'], 11);
        add_action('woocommerce_single_product_summary', [__CLASS__, 'single_enquire_block'], 35);
    }

    /* ------------------------------------------------------------ options */

    public static function option(string $key, string $default = ''): string {
        $v = get_option('bunty_catalogue_' . $key, $default);
        return is_string($v) ? $v : $default;
    }

    public static function whatsapp_number(): string {
        $num = preg_replace('/\D+/', '', self::option('whatsapp', self::DEFAULT_WHATSAPP));
        return $num ?: self::DEFAULT_WHATSAPP;
    }

    private static function cart_locked(): bool {
        return self::option('disable_cart', '0') === '1';
    }

    private static function checkout_locked(): bool {
        return self::option('disable_checkout', '1') === '1';
    }

    private static function private_mode(): bool {
        return self::option('private_mode', '1') === '1';
    }

    public static function register_settings(): void {
        $text = ['type' => 'string', 'sanitize_callback' => 'sanitize_text_field', 'show_in_rest' => true];
        register_setting('bunty_catalogue', 'bunty_catalogue_whatsapp', $text + ['default' => self::DEFAULT_WHATSAPP]);
        register_setting('bunty_catalogue', 'bunty_catalogue_enquiry_email', [
            'type' => 'string', 'default' => '', 'sanitize_callback' => 'sanitize_email', 'show_in_rest' => true,
        ]);
        register_setting('bunty_catalogue', 'bunty_catalogue_disable_cart', $text + ['default' => '0']);
        register_setting('bunty_catalogue', 'bunty_catalogue_disable_checkout', $text + ['default' => '1']);
        register_setting('bunty_catalogue', 'bunty_catalogue_private_mode', $text + ['default' => '1']);
        register_setting('bunty_catalogue', 'bunty_catalogue_access_links', [
            'type' => 'string', 'default' => '', 'show_in_rest' => true,
            'sanitize_callback' => function ($v) {
                return is_string($v) ? sanitize_textarea_field($v) : '';
            },
        ]);
        register_setting('bunty_catalogue', 'bunty_catalogue_visitors', [
            'type' => 'string', 'default' => '[]', 'show_in_rest' => true,
            'sanitize_callback' => function ($v) {
                if (!is_string($v)) {
                    return '[]';
                }
                $decoded = json_decode($v, true);
                return is_array($decoded) ? wp_json_encode(array_values($decoded)) : '[]';
            },
        ]);
    }

    /* ----------------------------------------------------- private access */

    /** @return array<string,string> token => label */
    private static function tokens(): array {
        $out = [];
        foreach (preg_split('/\r\n|\r|\n/', self::option('access_links')) as $line) {
            $line = trim($line);
            if ($line === '') {
                continue;
            }
            $parts = array_map('trim', explode('|', $line, 3));
            $token = count($parts) >= 2 ? $parts[1] : $parts[0];
            $label = count($parts) >= 2 ? $parts[0] : 'Link';
            if (strlen($token) >= 8) {
                $out[$token] = $label;
            }
        }
        return $out;
    }

    /** @return array<string,string[]> token => catalogue slugs it is limited to (empty = everything) */
    private static function token_slugs(): array {
        $out = [];
        foreach (preg_split('/\r\n|\r|\n/', self::option('access_links')) as $line) {
            $parts = array_map('trim', explode('|', trim($line), 3));
            if (count($parts) < 2 || strlen($parts[1]) < 8) {
                continue;
            }
            $slugs = [];
            if (isset($parts[2]) && $parts[2] !== '') {
                foreach (explode(',', $parts[2]) as $slug) {
                    $slug = sanitize_title($slug);
                    if ($slug !== '') {
                        $slugs[] = $slug;
                    }
                }
            }
            $out[$parts[1]] = $slugs;
        }
        return $out;
    }

    /** Catalogue slugs the current visitor is limited to. Empty for staff and unrestricted links. */
    private static function allowed_slugs(): array {
        static $cache = null;
        if ($cache !== null) {
            return $cache;
        }
        $cache = [];
        if (is_user_logged_in() || !self::private_mode()) {
            return $cache;
        }
        $cookie = isset($_COOKIE[self::COOKIE]) ? (string) $_COOKIE[self::COOKIE] : '';
        if ($cookie === '') {
            return $cache;
        }
        foreach (self::token_slugs() as $token => $slugs) {
            if (hash_equals(self::cookie_hash((string) $token), $cookie)) {
                $cache = $slugs;
                break;
            }
        }
        return $cache;
    }

    /** Limit every product list and product page to the catalogues this link was made for. */
    public static function restrict_query($query): void {
        if (is_admin() || !($query instanceof WP_Query)) {
            return;
        }
        $slugs = self::allowed_slugs();
        if (!$slugs) {
            return;
        }
        $type = $query->get('post_type');
        $is_product = $type === 'product' || (is_array($type) && in_array('product', $type, true));
        if (!$is_product && $query->is_main_query() && ($query->is_post_type_archive('product') || $query->is_tax('product_cat') || $query->is_tax('product_tag'))) {
            $is_product = true;
        }
        if (!$is_product) {
            return;
        }
        $tax_query = $query->get('tax_query');
        $tax_query = is_array($tax_query) ? $tax_query : [];
        $tax_query[] = [
            'taxonomy' => 'product_cat',
            'field' => 'slug',
            'terms' => $slugs,
            'operator' => 'IN',
        ];
        $query->set('tax_query', $tax_query);
    }

    /** A product page outside the link's catalogues does not exist for that visitor. */
    public static function restrict_single(): void {
        if (!is_singular('product')) {
            return;
        }
        $slugs = self::allowed_slugs();
        if (!$slugs) {
            return;
        }
        $in = wp_get_object_terms(get_queried_object_id(), 'product_cat', ['fields' => 'slugs']);
        if (is_wp_error($in) || !array_intersect($slugs, $in)) {
            global $wp_query;
            $wp_query->set_404();
            status_header(404);
            nocache_headers();
        }
    }

    /** Hide category names the visitor's link does not include. */
    public static function restrict_terms_args($args, $taxonomies) {
        if (is_admin() || !in_array('product_cat', (array) $taxonomies, true)) {
            return $args;
        }
        $slugs = self::allowed_slugs();
        if ($slugs && empty($args['slug']) && empty($args['include']) && empty($args['name'])) {
            $args['slug'] = $slugs;
        }
        return $args;
    }

    private static function cookie_hash(string $token): string {
        return hash_hmac('sha256', $token, wp_salt('auth'));
    }

    private static function has_valid_cookie(): bool {
        $cookie = isset($_COOKIE[self::COOKIE]) ? (string) $_COOKIE[self::COOKIE] : '';
        if ($cookie === '') {
            return false;
        }
        foreach (array_keys(self::tokens()) as $token) {
            if (hash_equals(self::cookie_hash($token), $cookie)) {
                return true;
            }
        }
        return false;
    }

    private static function token_matches(string $given): bool {
        foreach (array_keys(self::tokens()) as $token) {
            if (hash_equals($token, $given)) {
                return true;
            }
        }
        return false;
    }

    public static function gate_private(): void {
        if (!self::private_mode() || is_user_logged_in()) {
            return;
        }
        // Never let a CDN keep a copy: access depends on the visitor's cookie.
        nocache_headers();
        if (is_robots()) {
            return;
        }

        if (isset($_SERVER['REQUEST_METHOD']) && $_SERVER['REQUEST_METHOD'] === 'POST' && isset($_POST['bunty_reg'])) {
            self::handle_form_post();
        }

        if (self::has_valid_cookie()) {
            // Already let in. Drop the token from the address bar.
            if (isset($_GET['access'])) {
                wp_safe_redirect(remove_query_arg('access'));
                exit;
            }
            return;
        }

        $given = isset($_GET['access']) ? sanitize_text_field(wp_unslash($_GET['access'])) : '';
        if ($given !== '' && self::token_matches($given)) {
            self::render_register_page($given);
        }
        self::render_private_page();
    }

    private static function grant_cookie(string $token): void {
        setcookie(self::COOKIE, self::cookie_hash($token), [
            'expires' => time() + self::COOKIE_DAYS * DAY_IN_SECONDS,
            'path' => '/',
            'secure' => is_ssl(),
            'httponly' => true,
            'samesite' => 'Lax',
        ]);
    }

    /** A new phone must say which shop it is before the catalogue opens. */
    private static function render_register_page(string $token, string $error = '', string $shop = '', string $mobile = ''): void {
        status_header(200);
        header('Content-Type: text/html; charset=utf-8');
        header('X-Robots-Tag: noindex, nofollow');
        $name = esc_html(get_bloginfo('name'));
        $action = esc_url(add_query_arg('access', rawurlencode($token), home_url('/')));
        $nonce = esc_attr(wp_create_nonce('bunty_register'));
        $token_attr = esc_attr($token);
        $error_html = esc_html($error);
        $shop_attr = esc_attr($shop);
        $mobile_attr = esc_attr($mobile);
        echo '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            . '<meta name="viewport" content="width=device-width,initial-scale=1">'
            . '<meta name="robots" content="noindex,nofollow"><title>' . $name . '</title>'
            . '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#fff1d6;'
            . 'font-family:"Trebuchet MS",system-ui,sans-serif;color:#2b2540;padding:24px}'
            . '.b{max-width:420px;width:100%;background:#fff;border:2px solid #f1dcb4;border-radius:24px;padding:32px 26px;'
            . 'box-shadow:0 12px 32px rgba(43,37,64,.1)}h1{font-size:1.5rem;margin:.2em 0}p{line-height:1.5;color:#5a5470}'
            . 'label{display:block;font-weight:700;margin:14px 0 6px}'
            . 'input{width:100%;box-sizing:border-box;padding:.75rem .9rem;border:2px solid #f1dcb4;border-radius:12px;font:inherit}'
            . 'button{width:100%;margin-top:16px;background:#1fa855;color:#fff;border:0;font:inherit;font-weight:700;'
            . 'padding:.85rem 1.2rem;border-radius:999px;cursor:pointer}'
            . '.err{color:#c2414a;font-weight:700;min-height:1.2em}</style></head><body><div class="b">'
            . '<div style="font-size:2.4rem">&#127880;</div><h1>' . $name . '</h1>'
            . '<p>Enter your shop name and mobile number to open the catalogue. Your Bunty representative will see this.</p>'
            . '<form id="bunty-reg" method="post" action="' . $action . '">'
            . '<input type="hidden" name="bunty_reg" value="1">'
            . '<input type="hidden" name="nonce" value="' . $nonce . '">'
            . '<input type="hidden" name="token" value="' . $token_attr . '">'
            . '<label for="bunty-shop">Shop name</label>'
            . '<input id="bunty-shop" name="shop" required maxlength="80" autocomplete="organization" value="' . $shop_attr . '">'
            . '<label for="bunty-mobile">Mobile number</label>'
            . '<input id="bunty-mobile" name="mobile" required inputmode="numeric" autocomplete="tel" maxlength="16" placeholder="10-digit mobile" value="' . $mobile_attr . '">'
            . '<p class="err">' . $error_html . '</p>'
            . '<button type="submit">Open the catalogue</button></form></div></body></html>';
        exit;
    }

    /**
     * Validate a registration and record it. Returns an error message, or '' when saved.
     */
    private static function register_core(string $token, string $shop, string $mobile): string {
        if ($token === '' || !self::token_matches($token)) {
            return 'This link is no longer valid. Ask your Bunty representative for a new one.';
        }
        $shop = trim((string) preg_replace('/\s+/', ' ', $shop));
        $mobile = (string) preg_replace('/\D+/', '', $mobile);
        if (strlen($shop) < 2 || strlen($shop) > 80) {
            return 'Enter the shop name.';
        }
        if (strlen($mobile) < 10 || strlen($mobile) > 13) {
            return 'Enter a mobile number with at least 10 digits.';
        }

        $cap_key = 'bunty_reg_' . substr(hash('sha256', $token), 0, 16);
        $count = (int) get_transient($cap_key);
        if ($count >= 100) {
            return 'Too many shops opened this link just now. Please try again in an hour.';
        }
        set_transient($cap_key, $count + 1, HOUR_IN_SECONDS);

        $raw = get_option('bunty_catalogue_visitors', '[]');
        $rows = json_decode(is_string($raw) ? $raw : '[]', true);
        if (!is_array($rows)) {
            $rows = [];
        }
        $rows[] = [
            'token' => $token,
            'shop' => $shop,
            'mobile' => $mobile,
            'at' => gmdate('c'),
        ];
        if (count($rows) > 2000) {
            $rows = array_slice($rows, -2000);
        }
        update_option('bunty_catalogue_visitors', wp_json_encode(array_values($rows)), false);
        return '';
    }

    /** The form is a normal page submit: the cookie is set on a top-level response, which every phone browser keeps. */
    private static function handle_form_post(): void {
        $token = isset($_POST['token']) ? sanitize_text_field(wp_unslash($_POST['token'])) : '';
        $shop = isset($_POST['shop']) ? sanitize_text_field(wp_unslash($_POST['shop'])) : '';
        $mobile = isset($_POST['mobile']) ? sanitize_text_field(wp_unslash($_POST['mobile'])) : '';
        if ($token === '' || !self::token_matches($token)) {
            self::render_private_page();
        }
        $nonce = isset($_POST['nonce']) ? sanitize_text_field(wp_unslash($_POST['nonce'])) : '';
        $error = wp_verify_nonce($nonce, 'bunty_register')
            ? self::register_core($token, $shop, $mobile)
            : 'The page was open too long. Please try again.';
        if ($error !== '') {
            self::render_register_page($token, $error, $shop, $mobile);
        }
        self::grant_cookie($token);
        wp_safe_redirect(home_url('/'), 303);
        exit;
    }

    /** Kept so any older open page still works. */
    public static function register_visitor(): void {
        $nonce = isset($_POST['nonce']) ? sanitize_text_field(wp_unslash($_POST['nonce'])) : '';
        if (!wp_verify_nonce($nonce, 'bunty_register')) {
            wp_send_json_error(['message' => 'Please reload the page and try again.'], 403);
        }
        $token = isset($_POST['token']) ? sanitize_text_field(wp_unslash($_POST['token'])) : '';
        $shop = isset($_POST['shop']) ? sanitize_text_field(wp_unslash($_POST['shop'])) : '';
        $mobile = isset($_POST['mobile']) ? sanitize_text_field(wp_unslash($_POST['mobile'])) : '';
        $error = self::register_core($token, $shop, $mobile);
        if ($error !== '') {
            wp_send_json_error(['message' => $error], 400);
        }
        self::grant_cookie($token);
        wp_send_json_success(['redirect' => home_url('/')]);
    }

    public static function gate_rest($result, $server = null, $request = null) {
        if ($result !== null || !$request || !self::private_mode() || is_user_logged_in() || self::has_valid_cookie()) {
            return $result;
        }
        $route = (string) $request->get_route();
        if (strpos($route, '/wc/store') === 0 || strpos($route, '/wp/v2') === 0) {
            return new WP_Error('bunty_private', 'This catalogue is private.', ['status' => 401]);
        }
        return $result;
    }

    private static function render_private_page(): void {
        status_header(403);
        header('Content-Type: text/html; charset=utf-8');
        header('X-Robots-Tag: noindex, nofollow');
        $name = esc_html(get_bloginfo('name'));
        $wa = esc_url(self::wa_link('Hi, please send me the catalogue link.'));
        echo '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            . '<meta name="viewport" content="width=device-width,initial-scale=1">'
            . '<meta name="robots" content="noindex,nofollow"><title>' . $name . '</title>'
            . '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#fff1d6;'
            . 'font-family:"Trebuchet MS",system-ui,sans-serif;color:#2b2540;text-align:center;padding:24px}'
            . '.b{max-width:420px;background:#fff;border:2px solid #f1dcb4;border-radius:24px;padding:36px 28px;'
            . 'box-shadow:0 12px 32px rgba(43,37,64,.1)}h1{font-size:1.6rem;margin:.2em 0}p{line-height:1.5;color:#5a5470}'
            . 'a{display:inline-block;margin-top:12px;background:#1fa855;color:#fff;text-decoration:none;font-weight:700;'
            . 'padding:.8rem 1.5rem;border-radius:999px}</style></head><body><div class="b">'
            . '<div style="font-size:2.4rem">&#127880;</div><h1>' . $name . '</h1>'
            . '<p>This catalogue is private. Please ask your Bunty representative for your access link.</p>'
            . '<a href="' . $wa . '">Message us on WhatsApp</a></div></body></html>';
        exit;
    }

    public static function robots_noindex(array $robots): array {
        $robots['noindex'] = true;
        $robots['nofollow'] = true;
        unset($robots['max-image-preview']);
        return $robots;
    }

    public static function robots_txt($output, $public) {
        return "User-agent: *\nDisallow: /\n";
    }

    public static function robots_header(): void {
        if (!headers_sent()) {
            header('X-Robots-Tag: noindex, nofollow', true);
        }
    }

    /* ----------------------------------------------------------- settings */

    public static function settings_page(): void {
        add_options_page('Bunty Catalogue', 'Bunty Catalogue', 'manage_options', 'bunty-catalogue', [__CLASS__, 'render_settings']);
    }

    public static function render_settings(): void {
        if (!current_user_can('manage_options')) {
            return;
        }
        $check = function (string $key, string $default): string {
            return checked(self::option($key, $default), '1', false);
        };
        echo '<div class="wrap"><h1>Bunty Catalogue Mode</h1>';
        echo '<form method="post" action="options.php">';
        settings_fields('bunty_catalogue');
        echo '<table class="form-table">';
        echo '<tr><th>WhatsApp number</th><td><input name="bunty_catalogue_whatsapp" type="text" class="regular-text" value="' . esc_attr(self::option('whatsapp', self::DEFAULT_WHATSAPP)) . '" /><p class="description">Digits only, with country code.</p></td></tr>';
        echo '<tr><th>Enquiry email</th><td><input name="bunty_catalogue_enquiry_email" type="email" class="regular-text" value="' . esc_attr(self::option('enquiry_email')) . '" /></td></tr>';
        echo '<tr><th>Private catalogue</th><td><input type="hidden" name="bunty_catalogue_private_mode" value="0" /><label><input name="bunty_catalogue_private_mode" type="checkbox" value="1" ' . $check('private_mode', '1') . ' /> Only people with an access link can open the site (hidden from Google)</label></td></tr>';
        echo '<tr><th>Access links</th><td><textarea name="bunty_catalogue_access_links" rows="6" class="large-text code" placeholder="Shop or person|secret-code">' . esc_textarea(self::option('access_links')) . '</textarea><p class="description">One per line as <code>Name|secret-code</code> (code at least 8 letters/numbers). Delete a line to switch that link off. The shop desk can create these too. A new phone must enter a shop name and mobile number before the catalogue opens.</p>';
        foreach (self::tokens() as $token => $label) {
            $url = esc_url(add_query_arg('access', rawurlencode($token), home_url('/')));
            echo '<p><strong>' . esc_html($label) . ':</strong> <input type="text" readonly class="large-text code" value="' . $url . '" onclick="this.select()" /></p>';
        }
        echo '</td></tr>';
        echo '<tr><th>Cart</th><td><input type="hidden" name="bunty_catalogue_disable_cart" value="0" /><label><input name="bunty_catalogue_disable_cart" type="checkbox" value="1" ' . $check('disable_cart', '0') . ' /> Lock the cart (show only "Enquire on WhatsApp")</label></td></tr>';
        echo '<tr><th>Checkout</th><td><input type="hidden" name="bunty_catalogue_disable_checkout" value="0" /><label><input name="bunty_catalogue_disable_checkout" type="checkbox" value="1" ' . $check('disable_checkout', '1') . ' /> Lock checkout</label></td></tr>';
        echo '</table>';
        submit_button();
        echo '</form></div>';
    }

    public static function assets(): void {
        if (is_admin()) {
            return;
        }
        wp_register_style('bunty-catalogue', plugins_url('catalogue.css', __FILE__), [], '1.6.1');
        wp_enqueue_style('bunty-catalogue');
        if (function_exists('is_cart') && is_cart() && !self::cart_locked()) {
            wp_enqueue_script('bunty-cart-wa', plugins_url('cart-whatsapp.js', __FILE__), [], '1.6.1', true);
            wp_localize_script('bunty-cart-wa', 'buntyCart', [
                'number'   => self::whatsapp_number(),
                'storeApi' => esc_url_raw(rest_url('wc/store/v1/cart')),
            ]);
        }
        if (self::checkout_locked()) {
            wp_add_inline_style(
                'bunty-catalogue',
                '.wp-block-woocommerce-proceed-to-checkout-block,.wc-block-cart__submit,'
                . '.wc-block-mini-cart__footer-checkout,.wp-block-woocommerce-mini-cart-checkout-button-block,'
                . '.wc-block-components-express-payment{display:none!important}'
            );
        }
    }

    /* -------------------------------------------------------- cart/checkout */

    public static function maybe_disable_purchase($purchasable, $product) {
        return self::cart_locked() ? false : $purchasable;
    }

    public static function block_checkout_cart(): void {
        if (!function_exists('is_cart')) {
            return;
        }
        $is_checkout = is_checkout() && !is_wc_endpoint_url('order-received');
        if (self::checkout_locked() && $is_checkout) {
            wp_safe_redirect(self::cart_locked() ? wc_get_page_permalink('shop') : wc_get_cart_url());
            exit;
        }
        if (self::cart_locked() && is_cart()) {
            wp_safe_redirect(wc_get_page_permalink('shop'));
            exit;
        }
    }

    /* ----------------------------------------------------------- WhatsApp */

    public static function wa_link(string $text = ''): string {
        $msg = rawurlencode($text !== '' ? $text : 'Hi, I have an enquiry about your products.');
        return 'https://wa.me/' . self::whatsapp_number() . '?text=' . $msg;
    }

    private static function tidy(string $s): string {
        return strtolower(trim($s, " \t\n\r\0\x0B'\"`\u{2018}\u{2019}\u{201C}\u{201D}"));
    }

    private static function enquiry_text($product): string {
        $sku = (string) $product->get_sku();
        $name = (string) $product->get_name();
        $label = $name;
        if ($sku !== '' && self::tidy($sku) !== self::tidy($name)) {
            $label .= ' (SKU ' . $sku . ')';
        }
        return 'Hi, I want to enquire about ' . $label . ' - ' . get_permalink($product->get_id());
    }

    private static function product_from_block($block) {
        $post_id = isset($block->context['postId']) ? (int) $block->context['postId'] : 0;
        if (!$post_id && is_singular('product')) {
            $post_id = get_the_ID();
        }
        return $post_id && function_exists('wc_get_product') ? wc_get_product($post_id) : null;
    }

    /** Product grids: with the cart locked, replace Add to cart with an enquiry. */
    public static function block_loop_button($content, $parsed_block, $block) {
        if (!self::cart_locked()) {
            return $content;
        }
        $product = self::product_from_block($block);
        if (!$product) {
            return $content;
        }
        $url = esc_url(self::wa_link(self::enquiry_text($product)));
        return '<div class="wp-block-button wc-block-components-product-button has-text-align-center">'
            . '<a class="wp-block-button__link wp-element-button bunty-enquire" href="' . $url . '" target="_blank" rel="noopener">Enquire on WhatsApp</a></div>';
    }

    /** Product page: enquiry box replaces (cart locked) or follows (cart open) the add-to-cart form. */
    public static function block_single_box($content, $parsed_block, $block) {
        $product = self::product_from_block($block);
        if (!$product) {
            return $content;
        }
        return self::cart_locked() ? self::enquiry_box($product) : $content . self::enquiry_box($product, true);
    }

    private static function enquiry_box($product, bool $compact = false): string {
        $url = esc_url(self::wa_link(self::enquiry_text($product)));
        $note = $compact
            ? 'Prices are wholesale rates. Prefer to talk? Message us and we will confirm stock and the final price.'
            : 'Prices are wholesale rates. Message us and we will confirm stock and the final price.';
        return '<div class="bunty-enquire-box">'
            . '<a class="wp-element-button button alt bunty-enquire" href="' . $url . '" target="_blank" rel="noopener">Enquire on WhatsApp</a>'
            . '<p class="bunty-note">' . esc_html($note) . '</p></div>';
    }

    public static function loop_enquire_button(): void {
        global $product;
        if (!$product || wp_is_block_theme() || !self::cart_locked()) {
            return;
        }
        echo '<a class="button bunty-enquire" href="' . esc_url(self::wa_link(self::enquiry_text($product))) . '" target="_blank" rel="noopener">Enquire on WhatsApp</a>';
    }

    public static function single_enquire_block(): void {
        global $product;
        if (!$product || wp_is_block_theme()) {
            return;
        }
        echo self::enquiry_box($product, !self::cart_locked()); // phpcs:ignore WordPress.Security.EscapeOutput
    }

    public static function floating_whatsapp(): void {
        if (is_admin()) {
            return;
        }
        $icon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2C6.5 2 2 6.1 2 11.2c0 2.1.8 4.1 2.2 5.7L3 21.5l4.8-1.7c1.2.5 2.8.9 4.2.9 5.5 0 10-4.1 10-9.2S17.5 2 12 2z"/></svg>';
        echo '<a class="bunty-wa-float" href="' . esc_url(self::wa_link()) . '" target="_blank" rel="noopener" aria-label="Chat on WhatsApp">' . $icon . '<span>Chat with us</span></a>'; // phpcs:ignore WordPress.Security.EscapeOutput
    }

    public static function register_shortcodes(): void {
        add_shortcode('bunty_whatsapp', function ($atts) {
            $a = shortcode_atts(['text' => 'Chat on WhatsApp'], $atts);
            return '<a class="button bunty-enquire" href="' . esc_url(self::wa_link()) . '" target="_blank" rel="noopener">' . esc_html($a['text']) . '</a>';
        });
    }
}

add_action('plugins_loaded', ['Bunty_Catalogue_Mode', 'init']);
