/** "Think first": the student answers the thinking questions before seeing anything. */

const QUESTIONS = [
  ["threat", "1. What is your opponent threatening?"],
  ["forcing", "2. Which checks and captures do you have?"],
  ["worst", "3. Which of your pieces is doing the least?"],
  ["candidates", "4. Which two or three moves are you considering?"],
];

export function openThinkForm(form, { onSubmit, onCancel }) {
  const fields = QUESTIONS.map(([name, question]) => {
    const label = document.createElement("label");
    label.textContent = question;
    const input = document.createElement("input");
    input.name = name;
    input.maxLength = 400;
    input.autocomplete = "off";
    label.append(input);
    return label;
  });
  const choice = document.createElement("p");
  choice.className = "note";
  choice.textContent = "5. Play your move on the board.";
  const row = document.createElement("div");
  row.className = "row";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = "Cancel";
  const submit = document.createElement("button");
  submit.type = "button";
  submit.className = "accent";
  submit.textContent = "Show me";
  submit.disabled = true;
  row.append(cancel, submit);
  form.replaceChildren(...fields, choice, row);
  form.hidden = false;
  document.body.classList.add("thinking-mode");
  fields[0].querySelector("input").focus();

  let uci = null;
  const close = () => {
    form.hidden = true;
    form.replaceChildren();
    document.body.classList.remove("thinking-mode");
  };
  cancel.onclick = () => { close(); onCancel(); };
  submit.onclick = () => {
    const answers = Object.fromEntries([...form.querySelectorAll("input")].map((i) => [i.name, i.value]));
    close();
    onSubmit({ ...answers, choice: uci });
  };
  return {
    close,
    choose(move) {
      uci = move;
      choice.textContent = `5. Your move: ${move.slice(0, 2)} → ${move.slice(2, 4)} (play another to change it)`;
      submit.disabled = false;
    },
  };
}
