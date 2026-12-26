// Keep both languages in the HTML and switch in place, even on file://.
const language = document.querySelector('.language');
const translations = [...document.querySelectorAll('[data-en]')].map(node => {
  const property = {IMG: 'alt', META: 'content'}[node.tagName] || 'textContent';
  return {node, property, chinese: node[property]};
});
const guides = document.querySelectorAll('a[href$=".zh-CN.md"]');

function setLanguage(english) {
  document.documentElement.lang = english ? 'en' : 'zh-CN';
  for (const {node, property, chinese} of translations) {
    node[property] = english ? node.dataset.en : chinese;
  }
  for (const link of guides) {
    link.href = link.href.replace(/(?:\.zh-CN)?\.md$/, english ? '.md' : '.zh-CN.md');
  }
  language.lang = english ? 'zh-CN' : 'en';
  language.setAttribute('aria-label', english ? '简体中文' : 'English');
  language.querySelector('span').textContent = english ? '中文' : 'EN';
}

const requested = new URLSearchParams(location.search).get('lang');
setLanguage(requested ? requested === 'en' : !navigator.language.startsWith('zh'));
language.hidden = false;
language.addEventListener('click', () => {
  setLanguage(language.lang === 'en');
  if (location.protocol !== 'file:') {
    const url = new URL(location.href);
    url.searchParams.set('lang', document.documentElement.lang);
    history.replaceState(null, '', url);
  }
  updateLocation();
});

const links = [...document.querySelectorAll('nav a')];
const sections = links.map(link => document.querySelector(link.hash));
const header = document.querySelector('header');
function updateLocation() {
  const atEnd = scrollY + innerHeight >= document.documentElement.scrollHeight - 1;
  let index = links.length - 1;
  if (atEnd) {
    // Tall windows can reach the same scroll position for both lower sections.
    const target = links.findIndex(link => link.hash === location.hash);
    if (target >= 0 && sections[target].getBoundingClientRect().top >= header.offsetHeight - 1) index = target;
    if (scrollY === 0 && target < 1) index = 0;
  } else {
    while (index > 0 && sections[index].getBoundingClientRect().top > innerHeight * .4) index--;
  }
  if (!links[index].hasAttribute('aria-current')) {
    for (const link of links) link.removeAttribute('aria-current');
    links[index].setAttribute('aria-current', 'location');
  }
}
window.addEventListener('scroll', updateLocation);
window.addEventListener('resize', updateLocation);
window.addEventListener('hashchange', updateLocation);
updateLocation();

// Native scroll snapping handles touch, trackpads and keyboard navigation alike.
const frames = document.querySelector('.frames');
const choices = [...document.querySelectorAll('.picker a')];
const captions = document.querySelectorAll('.captions p');
let currentPhoto;
function updatePhoto() {
  const active = Math.round(frames.scrollLeft / frames.clientWidth);
  if (active === currentPhoto || !choices[active]) return;
  currentPhoto = active;
  for (const [index, choice] of choices.entries()) {
    if (index === active) choice.setAttribute('aria-current', 'true');
    else choice.removeAttribute('aria-current');
    captions[index].hidden = index !== active;
  }
}
for (const [index, choice] of choices.entries()) {
  choice.addEventListener('click', event => {
    event.preventDefault();
    frames.scrollTo({left: index * frames.clientWidth});
  });
}
frames.addEventListener('scroll', updatePhoto);
updatePhoto();
