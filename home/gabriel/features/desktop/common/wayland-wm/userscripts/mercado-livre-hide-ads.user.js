// ==UserScript==
// @name         Mercado Livre — Hide sponsored results
// @namespace    local.gabs/mercado-livre-hide-ads
// @version      1
// @match        https://lista.mercadolivre.com.br/*
// @run-at       document-end
// @noframes
// @grant        none
// ==/UserScript==

(function () {
  const style = document.createElement('style');
  style.textContent = `
    li.ui-search-layout__item:has(.poly-component__ads-promotions[aria-label="Patrocinado"]) {
      display: none !important;
    }
  `;
  document.head.append(style);
})();
