// A question inside a panel. It takes the place of the buttons until it is answered.
import { $, isVisible } from "../../js/dom.js";

// id: the box with -text, -no and -yes. actions: the elements that are hidden while the question is open.
export function createQuestion(id, actions) {
  const box = $(id);
  let button = null; // gets the focus back
  let action = null;

  const show = (isOpen) => {
    box.hidden = !isOpen;
    for (const element of actions) element.hidden = isOpen;
  };
  const close = () => {
    show(false);
    action = null;
  };
  const cancel = () => {
    close();
    if (isVisible(button)) button.focus();
  };
  $(`${id}-no`).addEventListener("click", cancel);
  box.addEventListener("keydown", (event) => { if (event.key === "Escape") cancel(); });
  $(`${id}-yes`).addEventListener("click", async () => {
    const current = action;
    await current();
    if (action === current) cancel(); // still open, for example after an error
  });

  return {
    close,
    open({ from, text, yes, isFinal = false, run }) {
      button = from;
      action = run;
      $(`${id}-text`).textContent = text;
      $(`${id}-yes`).textContent = yes;
      $(`${id}-yes`).classList.toggle("destructive", isFinal);
      show(true);
      $(`${id}-no`).focus();
    }
  };
}
