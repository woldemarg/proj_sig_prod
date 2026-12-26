// The least of a document that the chat's modules need: elements with their children, among which a text is one, and
// the boxes of a scrolled one, which a test sets.

class Element {
  constructor(tag) {
    Object.assign(this, { tag, children: [], parent: null, className: "", scrollTop: 0, scrollHeight: 0, clientHeight: 100 });
  }

  #take(nodes) {
    return nodes.map((node) => {
      const taken = node instanceof Element ? node : Object.assign(new Element("#text"), { said: String(node) });
      taken.remove();
      taken.parent = this;
      return taken;
    });
  }

  append(...nodes) {
    this.children.push(...this.#take(nodes));
  }

  insertBefore(node, next) {
    const [taken] = this.#take([node]);
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, taken);
  }

  replaceChildren(...nodes) {
    for (const child of [...this.children]) child.remove();
    this.append(...nodes);
  }

  replaceWith(node) {
    this.parent.insertBefore(node, this);
    this.remove();
  }

  focus() {
    document.activeElement = this;
  }

  remove() {
    this.parent?.children.splice(this.parent.children.indexOf(this), 1);
    this.parent = null;
  }

  get textContent() {
    return this.said ?? this.children.map((child) => child.textContent).join("");
  }

  set textContent(text) {
    this.replaceChildren(...(text === "" ? [] : [text]));
  }
}

export const element = (tag, props = {}) => Object.assign(new Element(tag), props);

export const page = () => (globalThis.document = { createElement: (tag) => element(tag) });

// Every element under `node`, itself first, that `holds`.
export const all = (node, holds) => [...(holds(node) ? [node] : []), ...node.children.flatMap((child) => all(child, holds))];
