// Google Analytics for IGs that set analytics.active and analytics.tagId in input/data/features.yml.
// The tag id comes from this script's own data-tag-id attribute (AUTHOR-RULES.md rules 14 to 16), and only a Google
// Analytics (G-) id is used: a Google Tag Manager (GTM-) container runs whatever JavaScript its owner sets up.
(function () {
  var tagId = document.currentScript && document.currentScript.dataset.tagId;
  if (!tagId || !/^G-[A-Z0-9]+$/.test(tagId)) return;
  window.dataLayer = window.dataLayer || [];
  window.gtag = function () { window.dataLayer.push(arguments); };
  window.gtag('js', new Date());
  window.gtag('config', tagId);
})();
