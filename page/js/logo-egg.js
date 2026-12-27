// Header logo easter egg: each activation of the button shows the next scene.

const STAGES = 3;

// Loads one scene and returns its svg element. Throws if the file is missing or not an SVG.
async function loadStage(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const root = new DOMParser().parseFromString(await response.text(), 'image/svg+xml').documentElement;
  if (root.localName !== 'svg' || root.namespaceURI !== 'http://www.w3.org/2000/svg' || root.querySelector('parsererror')) {
    throw new Error('Not an SVG');
  }
  return document.importNode(root, true);
}

function titleOf(svg) {
  return svg.querySelector('title')?.textContent.trim() ?? '';
}

// button: native button that contains the inline stage 0 SVG.
// options.base: folder with stage-1.svg and so on. options.live: element with role="status".
export function initLogoEgg(button, { base = 'img/logo/', live = null } = {}) {
  const first = button.querySelector('svg');
  // Scenes seen so far, by stage number
  const scenes = [{ svg: first, name: button.getAttribute('aria-label') ?? titleOf(first) }];
  let stage = 0;
  let loading = false;

  button.addEventListener('click', async () => {
    if (loading) return;
    loading = true;
    const next = (stage + 1) % (STAGES + 1);
    try {
      if (!scenes[next]) {
        const svg = await loadStage(`${base}stage-${next}.svg`);
        scenes[next] = { svg, name: titleOf(svg) };
      }
      scenes[stage].svg.replaceWith(scenes[next].svg);
      stage = next;
      button.setAttribute('aria-label', scenes[next].name);
      if (live) live.textContent = titleOf(scenes[next].svg);
    } catch {
      // The current scene stays; the next activation tries again.
    } finally {
      loading = false;
    }
  });
}
