// Playback of the show and the jingles.

export function createPlayer({ onTime, onChange, onError }) {
  const show = new Audio();
  const excerpt = new Audio(); // plays the show in previews, so that the position of the show stays
  const jingle = new Audio();
  for (const element of [show, excerpt]) element.preload = "metadata";
  let showUrl = null;
  let ready = false;
  let mode = "idle"; // idle, play or preview
  let run = 0; // number of the current playback; a new one ends the old one
  let endStep = null;

  // Stops all sound and ends a running preview.
  function halt() {
    run += 1;
    for (const element of [show, excerpt, jingle]) element.pause();
    endStep?.();
    mode = "idle";
    return run;
  }

  function fail(error) {
    if (error?.name === "AbortError") return; // playback was stopped before it began
    halt();
    onChange();
    onError();
  }

  // Plays one element between two positions and resolves at the end or when stopped.
  function playStep(element, from, to) {
    return new Promise((resolve) => {
      let timer = 0;
      const finish = () => {
        clearTimeout(timer);
        element.removeEventListener("timeupdate", check);
        element.removeEventListener("ended", finish);
        endStep = null;
        element.pause();
        resolve();
      };
      const check = () => {
        const left = to - element.currentTime;
        clearTimeout(timer);
        if (left <= 0.01) finish();
        else if (left < 0.5) timer = setTimeout(check, left * 1000);
      };
      endStep = finish;
      element.addEventListener("timeupdate", check);
      element.addEventListener("ended", finish);
      element.currentTime = from;
      element.play().catch(fail);
    });
  }

  show.addEventListener("timeupdate", () => ready && onTime());
  show.addEventListener("ended", () => {
    if (mode === "play") mode = "idle";
    onChange();
  });
  for (const name of ["play", "pause"]) show.addEventListener(name, () => onChange());
  show.addEventListener("error", () => {
    if (!ready) return;
    ready = false;
    fail();
  });

  excerpt.addEventListener("error", () => mode === "preview" && fail());

  return {
    // Resolves with the length in seconds. Rejects if the browser cannot play the file.
    load(file) {
      this.unload();
      showUrl = URL.createObjectURL(file);
      const url = showUrl;
      return new Promise((resolve, reject) => {
        const settle = () => {
          if (url !== showUrl) return;
          show.removeEventListener("loadedmetadata", settle);
          show.removeEventListener("error", settle);
          if (!show.error && Number.isFinite(show.duration) && show.duration > 0) {
            ready = true;
            excerpt.src = url;
            resolve(show.duration);
          } else reject(new Error("not playable"));
        };
        show.addEventListener("loadedmetadata", settle);
        show.addEventListener("error", settle);
        show.src = url;
        show.load();
      });
    },
    unload() {
      halt();
      ready = false;
      if (showUrl) URL.revokeObjectURL(showUrl);
      showUrl = null;
      for (const element of [show, excerpt]) {
        element.removeAttribute("src");
        element.load();
      }
    },
    get position() { return show.currentTime; },
    get playing() { return mode === "play" && !show.paused; },
    seek(seconds) {
      if (mode === "preview") halt();
      show.currentTime = Math.min(Math.max(0, seconds), show.duration || 0);
      onTime();
      onChange();
    },
    toggle() {
      if (this.playing) {
        halt();
      } else {
        halt();
        mode = "play";
        show.play().catch(fail);
      }
      onChange();
    },
    // Steps: { from, to } plays a part of the show, { url } plays a jingle.
    async preview(steps) {
      const id = halt();
      mode = "preview";
      const jingleStep = steps.find((step) => step.url);
      if (jingleStep) {
        jingle.src = jingleStep.url;
        // Starting both elements within the click lets Safari play the second one later.
        for (const element of [excerpt, jingle]) {
          element.play().catch(() => {});
          element.pause();
        }
      }
      onChange();
      for (const step of steps) {
        if (step.url) await playStep(jingle, 0, Infinity);
        else await playStep(excerpt, step.from, step.to);
        if (run !== id) return false;
      }
      halt();
      onChange();
      return true;
    },
    stopAll() {
      halt();
      onChange();
    }
  };
}
