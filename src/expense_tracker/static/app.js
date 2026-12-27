// @ts-check
// No framework and no build step. Everything that came from a bank file is written with
// textContent, never as HTML, so a merchant name can not inject markup.

const PAGE_SIZE = 100;

/** @typedef {{month: string, spending_cents: number, income_cents: number, net_cents: number}} Month */

const state = {
  currency: "TRY",
  /** @type {string[]} */ categories: [],
  /** @type {Month[]} */ months: [],
  month: "",
  /** @type {string | null} */ category: null,
  query: "",
  shown: 0,
};

/** @param {string} id @returns {any} */
const $ = (id) => document.getElementById(id);

/**
 * Create an element. Strings become text nodes.
 * @param {string} tag @param {Record<string, any>} [props] @param {...(Node | string)} children
 * @returns {any}
 */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("aria-")) node.setAttribute(key, value);
    else if (key === "size") node.style.setProperty("--size", value);
    else /** @type {any} */ (node)[key] = value;
  }
  node.append(...children);
  return node;
}

// --- talking to the server

/** @param {string} path @param {RequestInit} [options] */
async function api(path, options) {
  const response = await fetch(`/api/${path}`, options);
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    const message = Array.isArray(detail) ? detail[0]?.msg : detail;
    throw new Error(message ?? `The server answered with ${response.status}.`);
  }
  return body;
}

/** @param {string} method @param {unknown} body */
const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

let statusTimer = 0;
/** @param {string} message */
function announce(message) {
  $("status").textContent = message;
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => ($("status").textContent = ""), 6000);
}

/** Run an action and show its failure instead of losing it. @param {() => Promise<unknown>} action */
async function attempt(action) {
  try {
    await action();
  } catch (error) {
    announce(error instanceof Error ? error.message : String(error));
  }
}

// --- formatting

/** @param {number} cents @param {Intl.NumberFormatOptions} [options] */
const money = (cents, options) =>
  new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: state.currency,
    currencyDisplay: "narrowSymbol",
    ...options,
  }).format(cents / 100);

/** @param {number} cents */
const whole = (cents) => money(cents, { maximumFractionDigits: 0 });

/** @param {string} month @param {Intl.DateTimeFormatOptions} options */
const monthName = (month, options) =>
  new Date(`${month}-01T00:00:00Z`).toLocaleDateString("en-GB", { ...options, timeZone: "UTC" });
/** @param {string} month */
const longMonth = (month) => monthName(month, { month: "long", year: "numeric" });

/** @param {number} n @param {string} one @param {string} [many] */
const count = (n, one, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

/** Smallest easily halved multiple of a power of ten that covers the value. @param {number} value */
function niceCeiling(value) {
  const power = 10 ** Math.floor(Math.log10(Math.max(value, 1)));
  return [1, 2, 3, 4, 5, 6, 8, 10].map((step) => step * power).find((limit) => limit >= value) ?? value;
}

// --- overview

function renderOverview() {
  const index = state.months.findIndex((m) => m.month === state.month);
  const current = state.months[index];
  const previous = state.months[index - 1];

  $("month-name").textContent = longMonth(current.month);
  $("month-spending").textContent = whole(current.spending_cents);
  let change = "spent. There is no earlier month to compare with.";
  if (previous) {
    const difference = current.spending_cents - previous.spending_cents;
    const name = monthName(previous.month, { month: "long" });
    change = difference
      ? `spent, ${whole(Math.abs(difference))} ${difference > 0 ? "more" : "less"} than in ${name}.`
      : `spent, the same as in ${name}.`;
  }
  $("month-change").textContent = change;
  $("month-facts").replaceChildren(
    el("div", {}, el("dt", {}, "Income"), el("dd", {}, whole(current.income_cents))),
    el(
      "div",
      {},
      el("dt", {}, current.net_cents < 0 ? "Overspent" : "Left over"),
      el("dd", {}, whole(Math.abs(current.net_cents))),
    ),
  );
  $("export").href = `/api/export.csv?month=${state.month}`;
  renderChart();
}

function renderChart() {
  const top = niceCeiling(Math.max(...state.months.map((m) => m.spending_cents)) / 100) * 100;
  const ticks = [0, top / 2, top].map((value) => {
    const line = el(
      "div",
      { className: "gridline", "aria-hidden": "true" },
      el("span", {}, money(value, { notation: "compact", maximumFractionDigits: 1, minimumFractionDigits: 0 })),
    );
    line.style.top = `calc(var(--plot) * ${1 - value / top})`;
    return line;
  });
  const months = state.months.map((m) =>
    el(
      "button",
      {
        type: "button",
        className: "month",
        size: `calc(var(--plot) * ${Math.max(m.spending_cents, 0) / top})`,
        "aria-pressed": String(m.month === state.month),
        "aria-label": `${longMonth(m.month)}: ${whole(m.spending_cents)} spent, ${whole(m.income_cents)} income`,
        onclick: () => attempt(() => openMonth(m.month)),
      },
      el("span", { className: "plot" }, el("i")),
      monthName(m.month, { month: "short" }).slice(0, 3),
      el(
        "span",
        { className: "tip" },
        el("b", {}, `${whole(m.spending_cents)} spent`),
        `${whole(m.income_cents)} income`,
      ),
    ),
  );
  const focused = [...$("chart").querySelectorAll(".month")].indexOf(document.activeElement);
  $("chart").replaceChildren(...ticks, ...months);
  months[focused]?.focus();

  $("chart-table").replaceChildren(
    el(
      "thead",
      {},
      el("tr", {}, ...["Month", "Spending", "Income", "Net"].map((h) => el("th", { scope: "col" }, h))),
    ),
    el(
      "tbody",
      {},
      ...state.months.map((m) =>
        el(
          "tr",
          {},
          el("td", {}, longMonth(m.month)),
          ...[m.spending_cents, m.income_cents, m.net_cents].map((v) => el("td", {}, money(v))),
        ),
      ),
    ),
  );
}

async function renderCategories() {
  const rows = await api(`reports/categories?month=${state.month}`);
  const largest = Math.max(1, ...rows.map((/** @type {any} */ r) => r.spending_cents));
  $("categories").parentElement.classList.toggle("filtered", state.category !== null);
  $("categories").replaceChildren(
    ...rows.map((/** @type {any} */ row) => {
      const difference = row.spending_cents - row.previous_cents;
      const versus = !row.previous_cents
        ? "nothing the month before"
        : difference
          ? `${whole(Math.abs(difference))} ${difference > 0 ? "more" : "less"} than the month before`
          : "same as the month before";
      return el(
        "li",
        {},
        el(
          "button",
          {
            type: "button",
            "aria-pressed": String(state.category === row.category),
            onclick: () =>
              attempt(() => filterBy(state.category === row.category ? null : row.category)),
          },
          el("span", {}, row.category),
          el("span", {}, whole(row.spending_cents)),
          el("i", { size: `${(Math.max(row.spending_cents, 0) / largest) * 100}%` }),
          el("small", {}, `${count(row.transactions, "transaction")}, ${versus}`),
        ),
      );
    }),
  );
  if (!rows.length) $("categories").append(el("li", {}, "No spending this month."));
}

// --- transactions

/** @param {string} selected */
const categoryOptions = (selected) =>
  state.categories.map((name) => el("option", { value: name, selected: name === selected }, name));

/** @param {any} item */
function transactionRow(item) {
  const select = el(
    "select",
    {
      "aria-label": `Category for ${item.description}`,
      className: item.category === "Uncategorised" ? "unknown" : "",
      onchange: () =>
        attempt(async () => {
          const category = select.value || null;
          await api(`transactions/${item.id}`, json("PATCH", { category }));
          await refresh();
          announce(category ? `Filed under ${category}.` : "The rules decide again.");
        }),
    },
    ...categoryOptions(item.category),
  );
  if (item.is_manual) select.append(el("option", { value: "" }, "Let the rules decide"));
  const day = new Date(`${item.date}T00:00:00Z`);
  return el(
    "li",
    {},
    el(
      "time",
      { dateTime: item.date },
      day.toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "UTC" }),
    ),
    el("span", { className: "what" }, item.description),
    select,
    el(
      "span",
      { className: item.amount_cents > 0 ? "sum in" : "sum" },
      money(item.amount_cents, { signDisplay: "exceptZero" }),
    ),
  );
}

let latestRequest = 0;
async function renderTransactions({ append = false } = {}) {
  const request = ++latestRequest;
  const offset = append ? state.shown : 0;
  const params = new URLSearchParams({
    month: state.month,
    q: state.query,
    limit: String(append ? PAGE_SIZE : Math.max(PAGE_SIZE, Math.min(state.shown, 500))),
    offset: String(offset),
  });
  if (state.category) params.set("category", state.category);
  const { items, total } = await api(`transactions?${params}`);
  if (request !== latestRequest) return; // a newer search has overtaken this one

  const rows = items.map(transactionRow);
  if (append) $("transactions").append(...rows);
  else $("transactions").replaceChildren(...rows);
  state.shown = offset + items.length;
  if (!state.shown) {
    $("transactions").append(el("li", { className: "none" }, "No transactions match."));
  }
  $("more").hidden = state.shown >= total;
  $("clear-filter").hidden = !state.category;
  $("clear-filter").textContent = `Only ${state.category}. Show all`;
}

// --- rules and imported files

async function renderRules() {
  const [rules, imports] = await Promise.all([api("rules"), api("imports")]);
  const row = (/** @type {any} */ rule) =>
    el(
      "li",
      {},
      el(
        "span",
        {},
        el("b", {}, rule.pattern),
        ` goes to ${rule.category}`,
        { any: "", in: ", money in only", out: ", money out only" }[
          /** @type {"any" | "in" | "out"} */ (rule.direction)
        ],
      ),
      el(
        "button",
        {
          type: "button",
          className: "link",
          "aria-label": `Delete rule ${rule.pattern}`,
          onclick: () =>
            attempt(async () => {
              const { recategorised } = await api(`rules/${rule.id}`, { method: "DELETE" });
              await refresh();
              announce(`Rule deleted, ${count(recategorised, "transaction")} refiled.`);
            }),
        },
        "Delete",
      ),
    );
  const own = rules.filter((/** @type {any} */ r) => !r.is_default);
  const defaults = rules.filter((/** @type {any} */ r) => r.is_default);
  $("user-rules").replaceChildren(
    ...(own.length ? own.map(row) : [el("li", {}, "None yet. Add one for a shop you use often.")]),
  );
  $("default-rules-title").textContent = `${count(defaults.length, "built-in rule")}`;
  $("default-rules").replaceChildren(...defaults.map(row));

  $("imports").replaceChildren(
    ...imports.map((/** @type {any} */ item) =>
      el(
        "li",
        {},
        el("span", {}, `${item.filename}, ${count(item.transactions, "transaction")}`),
        el(
          "button",
          {
            type: "button",
            className: "link",
            "aria-label": `Remove ${item.filename} and its transactions`,
            onclick: () => {
              const question = `Remove ${item.filename} and its ${count(item.transactions, "transaction")}? Categories you set by hand on them are lost.`;
              if (!confirm(question)) return;
              attempt(async () => {
                await api(`imports/${item.id}`, { method: "DELETE" });
                await refresh();
                announce("Import removed.");
              });
            },
          },
          "Remove",
        ),
      ),
    ),
  );
}

// --- navigation

/** Reload everything after data changed, staying on the current month if it still exists. */
async function refresh() {
  state.months = await api("reports/monthly");
  const hasData = state.months.length > 0;
  $("empty").hidden = hasData;
  $("report").hidden = !hasData;
  for (const node of document.querySelectorAll("[data-needs-data]")) {
    /** @type {HTMLElement} */ (node).hidden = !hasData;
  }
  if (!hasData) return;
  if (!state.months.some((m) => m.month === state.month)) {
    state.month = state.months[state.months.length - 1].month;
    state.category = null;
  }
  renderOverview();
  await Promise.all([renderCategories(), renderTransactions(), renderRules()]);
}

/** @param {string} month */
async function openMonth(month) {
  state.month = month;
  state.category = null;
  state.shown = 0;
  renderOverview();
  await Promise.all([renderCategories(), renderTransactions()]);
}

/** @param {string | null} category */
async function filterBy(category) {
  state.category = category;
  state.shown = 0;
  const focused = document.activeElement?.closest("#categories li");
  const position = focused ? [...$("categories").children].indexOf(focused) : -1;
  await Promise.all([renderCategories(), renderTransactions()]);
  $("categories").children[position]?.querySelector("button")?.focus();
}

// --- importing

const dialog = /** @type {HTMLDialogElement} */ ($("import-dialog"));
const importForm = /** @type {HTMLFormElement} */ ($("import-form"));
const importButton = /** @type {HTMLButtonElement} */ (importForm.querySelector(".primary"));

/** @param {FormData} form */
const sendImport = (form) => api("imports", { method: "POST", body: form });

/** @param {any} result */
function importSummary(result) {
  const parts = [`${count(result.added, "new transaction")}`];
  if (result.duplicates) parts.push(`${result.duplicates} already imported`);
  if (result.errors.length) parts.push(`${count(result.errors.length, "line")} skipped`);
  return parts.join(", ");
}

let latestPreview = 0;
async function previewImport() {
  const request = ++latestPreview;
  importButton.disabled = true;
  importButton.textContent = "Import";
  const form = new FormData(importForm);
  const file = form.get("file");
  if (!(file instanceof File) || !file.name) return $("preview").replaceChildren();
  form.set("dry_run", "true");

  let result;
  try {
    result = await sendImport(form);
  } catch (error) {
    if (request !== latestPreview) return;
    const message = error instanceof Error ? error.message : String(error);
    return $("preview").replaceChildren(el("p", { className: "problem" }, message));
  }
  if (request !== latestPreview) return;

  const nodes = [el("p", {}, el("b", {}, `${importSummary(result)}.`))];
  for (const warning of result.warnings) nodes.push(el("p", { className: "problem" }, warning));
  if (result.errors.length) {
    const lines = result.errors
      .slice(0, 5)
      .map((/** @type {any} */ e) => el("li", {}, `Line ${e.line}: ${e.reason}`));
    if (result.errors.length > 5) lines.push(el("li", {}, `and ${result.errors.length - 5} more`));
    nodes.push(el("ul", { className: "problem" }, ...lines));
  }
  if (result.preview.length) {
    const heads = ["Date", "Description", "Category", "Amount"];
    nodes.push(
      el(
        "div",
        { className: "scroll" },
        el(
          "table",
          {},
          el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
          el(
            "tbody",
            {},
            ...result.preview.map((/** @type {any} */ row) =>
              el(
                "tr",
                {},
                el("td", {}, row.date),
                el("td", {}, row.description),
                el("td", {}, row.category),
                el("td", {}, money(row.amount_cents)),
              ),
            ),
          ),
        ),
      ),
    );
  }
  $("preview").replaceChildren(...nodes);
  importButton.disabled = !result.added;
  if (result.added) importButton.textContent = `Import ${count(result.added, "transaction")}`;
}

/** @param {any} result */
async function afterImport(result) {
  state.month = ""; // jump to the newest month
  state.shown = 0;
  await refresh();
  announce(`${importSummary(result)}.`);
}

// --- wiring

for (const button of document.querySelectorAll("[data-open-import]")) {
  button.addEventListener("click", () => {
    importForm.reset();
    previewImport();
    dialog.showModal();
  });
}
$("cancel-import").onclick = () => dialog.close();
importForm.addEventListener("change", () => attempt(previewImport));
importForm.addEventListener("submit", (event) => {
  event.preventDefault();
  importButton.disabled = true;
  attempt(async () => {
    try {
      const result = await sendImport(new FormData(importForm));
      dialog.close();
      await afterImport(result);
    } finally {
      importButton.disabled = false;
    }
  });
});

$("load-sample").onclick = () =>
  attempt(async () => {
    const sample = await (await fetch("/static/sample-statement.csv")).blob();
    const form = new FormData();
    form.set("file", sample, "sample-statement.csv");
    await afterImport(await sendImport(form));
  });

let searchTimer = 0;
$("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = $("search").value;
    state.shown = 0;
    attempt(renderTransactions);
  }, 200);
});
$("clear-filter").onclick = () => attempt(() => filterBy(null));
$("more").onclick = () => attempt(() => renderTransactions({ append: true }));

$("rule-form").addEventListener("submit", (/** @type {SubmitEvent} */ event) => {
  event.preventDefault();
  const form = /** @type {HTMLFormElement} */ (event.currentTarget);
  attempt(async () => {
    const rule = Object.fromEntries(new FormData(form));
    const { recategorised } = await api("rules", json("POST", rule));
    form.reset();
    await refresh();
    announce(`Rule added, ${count(recategorised, "transaction")} refiled.`);
  });
});

attempt(async () => {
  const meta = await api("meta");
  state.currency = meta.currency;
  state.categories = meta.categories;
  document.querySelector("[data-categories]")?.append(...categoryOptions("Groceries"));
  await refresh();
});
