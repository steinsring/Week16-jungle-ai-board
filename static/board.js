import { $, api, el, icon } from "./ui.js";

const names = { p: "폰", r: "룩", n: "나이트", b: "비숍", q: "퀸", k: "킹" };
const files = "abcdefgh";

export function turn(fen) {
  return fen.split(" ")[1] === "w" ? "백 차례" : "흑 차례";
}

export function board(fen, move, interactive = false) {
  const squares = fen
    .split(" ")[0]
    .replaceAll("/", "")
    .replace(/[1-8]/g, (n) => " ".repeat(Number(n)));
  const grid = el("div", "board");
  grid.setAttribute("role", "group");
  grid.setAttribute("aria-label", "체스판 · " + turn(fen));
  for (let i = 0; i < 64; i++) {
    const file = files[i % 8],
      rank = 8 - Math.floor(i / 8);
    const coord = file + rank;
    const square = el(interactive ? "button" : "div", "square");
    if (interactive) square.type = "button";
    else square.setAttribute("role", "img");
    square.dataset.coord = coord;
    if ((rank + i) % 2) square.classList.add("dark");
    if (move?.includes(coord)) square.classList.add("last");
    const piece = squares[i];
    let description = "빈 칸";
    if (piece !== " ") {
      const type = piece.toLowerCase(),
        black = piece === type;
      description = (black ? "흑 " : "백 ") + names[type];
      const image = icon(type, "pieces");
      image.classList.add(black ? "black" : "white");
      square.append(image);
    }
    square.setAttribute("aria-label", coord + " " + description);
    if (file === "a") square.append(el("span", "rank", rank));
    if (rank === 1) square.append(el("span", "file", file));
    grid.append(square);
  }
  return grid;
}

function interactiveBoard({ fen, legal_moves: moves }, submit, error) {
  const grid = board(fen, null, true);
  const cells = [...grid.children];
  let selected = null;
  function select(coord) {
    selected = coord;
    for (const cell of cells) {
      const target = cell.dataset.coord;
      cell.classList.toggle("selected", target === coord);
      cell.classList.toggle(
        "legal",
        !!coord && moves.some((move) => move.startsWith(coord + target)),
      );
      cell.setAttribute("aria-pressed", String(target === coord));
    }
  }

  function play(from, to) {
    error.textContent = "";
    select(null);
    const options = moves.filter((move) => move.startsWith(from + to));
    if (!options.length) {
      error.textContent =
        "이 칸으로 이동할 수 없습니다. 다른 수를 시도해 주세요.";
      return;
    }
    if (options.length === 1) return submit(options[0]);
    const dialog = $("dialog");
    dialog.returnValue = "";
    dialog.onclose = () => {
      if (dialog.returnValue) submit(from + to + dialog.returnValue);
    };
    dialog.showModal();
  }

  function pick(coord) {
    error.textContent = "";
    if (coord === selected) select(null);
    else if (moves.some((move) => move.startsWith(coord))) select(coord);
    else if (selected) play(selected, coord);
    else
      error.textContent =
        turn(fen) + "입니다. 움직일 수 있는 기물을 선택해 주세요.";
  }

  for (const cell of cells) {
    const from = cell.dataset.coord;
    // Enter and space activate buttons without generating pointer events.
    cell.onclick = (event) => {
      if (event.detail === 0) pick(from);
    };
    cell.onpointerdown = (event) => {
      if (!event.isPrimary || event.button !== 0) return;
      const { pointerId, clientX, clientY } = event;
      cell.setPointerCapture(pointerId);
      const movable = moves.some((move) => move.startsWith(from));
      let dragging = false;
      const sprite = cell.querySelector("svg");
      cell.onpointermove = (e) => {
        if (!movable || e.pointerId !== pointerId) return;
        const dx = e.clientX - clientX,
          dy = e.clientY - clientY;
        if (!dragging && Math.hypot(dx, dy) < 5) return;
        if (!dragging) select(from);
        dragging = true;
        sprite.style.transform = "translate(" + dx + "px," + dy + "px)";
        cell.classList.add("moving");
      };
      function reset() {
        if (sprite) sprite.style.transform = "";
        cell.classList.remove("moving");
        cell.onpointerup = cell.onpointermove = cell.onpointercancel = null;
      }
      cell.onpointercancel = () => {
        reset();
        select(null);
      };
      cell.onpointerup = (e) => {
        if (e.pointerId !== pointerId) return;
        reset();
        const target = document
          .elementFromPoint(e.clientX, e.clientY)
          ?.closest(".square");
        if (!grid.contains(target)) return select(null);
        if (target === cell || !movable) pick(from);
        else play(from, target.dataset.coord);
      };
    };
  }
  return grid;
}

export function positionEditor() {
  const input = $("#fen"),
    area = $("#editor"),
    error = $("#board-error");
  let generation = 0,
    timer,
    position = null,
    played = null,
    pending = false;
  function clear() {
    clearTimeout(timer);
    generation++;
    pending = false;
    position = played = null;
    area.removeAttribute("inert");
    area.replaceChildren();
    error.textContent = "";
  }
  function render(afterFen) {
    const fen = position.fen;
    if (played) {
      const undo = el("button", "", "수 다시 두기");
      undo.type = "button";
      undo.onclick = () => {
        played = null;
        render();
      };
      area.replaceChildren(
        board(afterFen, played),
        el("strong", "", "실제 수 " + played + " · " + turn(afterFen)),
        undo,
      );
    } else {
      area.replaceChildren(
        interactiveBoard(position, preview, error),
        el("strong", "", turn(fen)),
        el(
          "p",
          "hint",
          position.legal_moves.length
            ? "실제 수를 기록하려면 기물을 끌거나 출발 칸과 도착 칸을 선택하세요. 수를 생략해도 됩니다."
            : "둘 수 있는 수가 없습니다.",
        ),
      );
    }
  }
  async function preview(move) {
    if (pending) return;
    const request = ++generation;
    pending = true;
    error.textContent = "";
    area.setAttribute("inert", "");
    try {
      const result = await api("/api/positions/validate", {
        fen: input.value.trim(),
        played_move_uci: move || null,
      });
      if (request !== generation) return;
      position = result;
      played = move || null;
      render(result.after_fen);
    } catch (e) {
      if (request === generation) error.textContent = e.message;
    } finally {
      if (request === generation) {
        area.removeAttribute("inert");
        pending = false;
      }
    }
  }
  input.oninput = () => {
    clear();
    if (input.value.trim()) timer = setTimeout(preview, 300);
  };
  $("#validate").onclick = async () => {
    if (!position && !pending) {
      clear();
      await preview();
    }
    if (position) area.scrollIntoView({ block: "nearest" });
  };
  $("#example").onclick = () => {
    input.value = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    clear();
    preview();
  };
  $("#detach").onclick = () => {
    input.value = "";
    clear();
  };
  return () => {
    if (input.value.trim() && (!position || pending)) {
      $(".attach").open = true;
      input.focus();
      throw new Error("보드에서 포지션을 확인한 뒤 등록해 주세요.");
    }
    return { fen: position?.fen || null, played_move_uci: played };
  };
}
