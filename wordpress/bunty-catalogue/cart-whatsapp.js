/* Bunty Catalogue: "Send my cart on WhatsApp" button for the block-based cart page. */
(function () {
  var cfg = window.buntyCart || {};
  if (!cfg.number) { return; }

  var BTN_ID = 'bunty-cart-wa';
  var QUOTES = /^[\s'"`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f]+|[\s'"`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f]+$/g;

  function decode(s) {
    var t = document.createElement('textarea');
    t.innerHTML = s || '';
    return t.value.replace(QUOTES, '');
  }

  function money(minor, totals) {
    var unit = totals.currency_minor_unit == null ? 2 : totals.currency_minor_unit;
    var n = parseInt(minor, 10) / Math.pow(10, unit);
    var sym = decode(totals.currency_symbol || '\u20b9');
    return sym + n.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: unit });
  }

  function buildMessage(cart) {
    var lines = ["Hi Bunty Balloon House, I'd like to order:", ''];
    (cart.items || []).forEach(function (it) {
      var line = '\u2022 ' + decode(it.name) + ' \u00d7 ' + it.quantity;
      var price = parseInt(it.totals && it.totals.line_total, 10);
      if (price > 0) { line += ' = ' + money(it.totals.line_total, it.totals); }
      lines.push(line);
    });
    var total = parseInt(cart.totals && cart.totals.total_price, 10);
    if (total > 0) {
      lines.push('', 'Total: ' + money(cart.totals.total_price, cart.totals));
    }
    lines.push('', 'Please confirm stock and the final price.');
    return lines.join('\n');
  }

  function send(btn) {
    var original = btn.textContent;
    btn.textContent = 'Opening WhatsApp\u2026';
    btn.setAttribute('aria-busy', 'true');
    // Open the tab synchronously so mobile browsers do not block the popup.
    var win = window.open('', '_blank');
    fetch(cfg.storeApi, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) { throw new Error('cart ' + r.status); } return r.json(); })
      .then(function (cart) {
        if (!cart.items || !cart.items.length) { throw new Error('empty'); }
        var url = 'https://wa.me/' + cfg.number + '?text=' + encodeURIComponent(buildMessage(cart));
        if (win) { win.location.href = url; } else { window.location.href = url; }
      })
      .catch(function () {
        if (win) { win.close(); }
        window.alert('Could not read your cart. Please refresh the page and try again.');
      })
      .then(function () {
        btn.textContent = original;
        btn.removeAttribute('aria-busy');
      });
  }

  function makeButton() {
    var wrap = document.createElement('div');
    wrap.id = BTN_ID;
    wrap.className = 'bunty-cart-wa';
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'bunty-cart-wa__btn';
    b.textContent = 'Send my cart on WhatsApp';
    b.addEventListener('click', function () { send(b); });
    var note = document.createElement('p');
    note.className = 'bunty-note';
    note.textContent = 'We will confirm stock and the final price on WhatsApp.';
    wrap.appendChild(b);
    wrap.appendChild(note);
    return wrap;
  }

  function sync() {
    var existing = document.getElementById(BTN_ID);
    var hasItems = document.querySelector('.wc-block-cart-items, .wp-block-woocommerce-filled-cart-block');
    var host = document.querySelector('.wc-block-cart__sidebar, .wp-block-woocommerce-cart-totals-block');
    if (!hasItems || !host) {
      if (existing) { existing.remove(); }
      return;
    }
    if (existing && host.contains(existing)) { return; }
    if (existing) { existing.remove(); }
    host.appendChild(makeButton());
  }

  var scheduled = false;
  function schedule() {
    if (scheduled) { return; }
    scheduled = true;
    window.requestAnimationFrame(function () { scheduled = false; sync(); });
  }

  function start() {
    sync();
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); } else { start(); }
})();
