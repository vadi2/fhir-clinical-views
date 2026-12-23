// the page's layout settles after the view has scrolled to its tab
addEventListener('load', () => {
  if (/^#clinical-view/.test(location.hash)) setTimeout(() => document.getElementById('tabs')?.scrollIntoView(), 200);
});
