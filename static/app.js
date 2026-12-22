const elements = {
  addBookButton: document.querySelector("#open-add-book"),
  dialog: document.querySelector("#add-book-dialog"),
  closeDialog: document.querySelector("#close-dialog"),
  addBookForm: document.querySelector("#add-book-form"),
  formError: document.querySelector("#form-error"),
  searchForm: document.querySelector("#search-form"),
  searchInput: document.querySelector("#search-input"),
  categoryFilter: document.querySelector("#category-filter"),
  bookList: document.querySelector("#book-list"),
  emptyState: document.querySelector("#empty-state"),
  resultsLabel: document.querySelector("#results-label"),
  goBack: document.querySelector("#go-back"),
  requestList: document.querySelector("#request-list"),
  queueEmpty: document.querySelector("#queue-empty"),
  processRequest: document.querySelector("#process-request"),
  queueCount: document.querySelector("#queue-count"),
  toast: document.querySelector("#toast"),
};

const searchHistory = [];
let currentBooks = [];
let lastSearch = "";
let toastTimer;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}

function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => elements.toast.classList.remove("visible"), 3200);
}

function escapeHTML(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

async function refreshStats() {
  const stats = await api("/api/stats");
  document.querySelector("#stat-total").textContent = stats.total;
  document.querySelector("#stat-available").textContent = stats.available;
  document.querySelector("#stat-borrowed").textContent = stats.borrowed;
  document.querySelector("#stat-pending").textContent = stats.pending;
}

async function refreshCategories() {
  const { categories } = await api("/api/categories");
  const selected = elements.categoryFilter.value;
  elements.categoryFilter.replaceChildren(new Option("All categories", ""));
  for (const category of categories) {
    elements.categoryFilter.add(new Option(category, category));
  }
  if (categories.includes(selected)) elements.categoryFilter.value = selected;
}

async function refreshBooks(search = elements.searchInput.value.trim()) {
  const query = new URLSearchParams();
  if (search) query.set("search", search);
  const { books } = await api(`/api/books${query.size ? `?${query}` : ""}`);
  currentBooks = books;
  renderBooks();
}

function renderBooks() {
  const category = elements.categoryFilter.value;
  const books = category
    ? currentBooks.filter((book) => book.category === category)
    : currentBooks;
  elements.resultsLabel.textContent = category ? `${category} · ${books.length} ${books.length === 1 ? "book" : "books"}` : `${books.length} ${books.length === 1 ? "book" : "books"}`;
  elements.bookList.replaceChildren();
  elements.emptyState.hidden = books.length > 0;
  for (const [index, book] of books.entries()) {
    const row = document.createElement("article");
    row.className = "book-row";
    const initial = escapeHTML(book.title.trim().charAt(0).toUpperCase());
    const action = book.available
      ? `<button class="book-action" type="button" data-borrow="${escapeHTML(book.id)}">Borrow book <span aria-hidden="true">→</span></button>`
      : '<button class="book-action unavailable" type="button" disabled>Checked out</button>';
    row.innerHTML = `
      <div class="book-cover cover-${index % 5}" aria-hidden="true">${initial}</div>
      <div class="book-info">
        <p class="book-title">${escapeHTML(book.title)}</p>
        <p class="book-byline">${escapeHTML(book.author)} <span>·</span> ${escapeHTML(book.category)} <span>·</span> ${escapeHTML(book.id)}</p>
      </div>
      ${action}`;
    elements.bookList.append(row);
  }
}

async function refreshQueue() {
  const { requests } = await api("/api/requests");
  elements.queueCount.textContent = requests.length;
  elements.queueEmpty.hidden = requests.length > 0;
  elements.processRequest.disabled = requests.length === 0;
  elements.requestList.replaceChildren();
  for (const [index, request] of requests.entries()) {
    const card = document.createElement("article");
    card.className = "request-card";
    card.innerHTML = `
      <div class="request-top">
        <span class="request-number">REQUEST #${String(request.id).padStart(3, "0")}</span>
        <span class="request-badge">${index === 0 ? "NEXT UP" : "IN QUEUE"}</span>
      </div>
      <p class="request-title">${escapeHTML(request.title)}</p>
      <p class="request-author">${escapeHTML(request.author)} · ${escapeHTML(request.book_id)}</p>`;
    elements.requestList.append(card);
  }
}

async function refreshAll(search = elements.searchInput.value.trim()) {
  const results = await Promise.allSettled([
    refreshStats(),
    refreshCategories(),
    refreshBooks(search),
    refreshQueue(),
  ]);
  const failed = results.find((result) => result.status === "rejected");
  if (failed) showToast(failed.reason.message);
}

elements.searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const search = elements.searchInput.value.trim();
  if (lastSearch && search !== lastSearch) searchHistory.push(lastSearch);
  lastSearch = search;
  elements.goBack.disabled = searchHistory.length === 0;
  refreshBooks(search).catch((error) => showToast(error.message));
});

elements.goBack.addEventListener("click", () => {
  const previous = searchHistory.pop();
  if (previous === undefined) return;
  elements.searchInput.value = previous;
  lastSearch = previous;
  elements.goBack.disabled = searchHistory.length === 0;
  refreshBooks(previous).catch((error) => showToast(error.message));
});

elements.searchInput.addEventListener("input", () => {
  if (!elements.searchInput.value.trim()) {
    if (lastSearch) searchHistory.push(lastSearch);
    lastSearch = "";
    elements.goBack.disabled = searchHistory.length === 0;
    refreshBooks("").catch((error) => showToast(error.message));
  }
});

elements.categoryFilter.addEventListener("change", renderBooks);
document.addEventListener("keydown", (event) => {
  if (event.key === "/" && document.activeElement.tagName !== "INPUT" && !elements.dialog.open) {
    event.preventDefault();
    elements.searchInput.focus();
  }
});

elements.bookList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-borrow]");
  if (!button) return;
  button.disabled = true;
  try {
    await api("/api/requests", {
      method: "POST",
      body: JSON.stringify({ book_id: button.dataset.borrow }),
    });
    showToast("Borrowing request added to the queue.");
    await refreshAll();
  } catch (error) {
    button.disabled = false;
    showToast(error.message);
  }
});

elements.processRequest.addEventListener("click", async () => {
  elements.processRequest.disabled = true;
  try {
    const { processed } = await api("/api/requests/process", {
      method: "POST",
      body: JSON.stringify({}),
    });
    showToast(`Request processed: ${processed.title}`);
    await refreshAll();
  } catch (error) {
    showToast(error.message);
    await refreshAll();
  }
});

elements.addBookButton.addEventListener("click", () => {
  elements.formError.textContent = "";
  elements.dialog.showModal();
  elements.addBookForm.elements.id.focus();
});
elements.closeDialog.addEventListener("click", () => elements.dialog.close());
elements.dialog.addEventListener("click", (event) => {
  if (event.target === elements.dialog) elements.dialog.close();
});

elements.addBookForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.formError.textContent = "";
  const formData = new FormData(elements.addBookForm);
  const book = Object.fromEntries(formData.entries());
  const submitButton = elements.addBookForm.querySelector('[type="submit"]');
  submitButton.disabled = true;
  try {
    await api("/api/books", { method: "POST", body: JSON.stringify(book) });
    elements.addBookForm.reset();
    elements.dialog.close();
    elements.searchInput.value = "";
    elements.categoryFilter.value = "";
    showToast("Book added to the collection.");
    await refreshAll("");
  } catch (error) {
    elements.formError.textContent = error.message;
  } finally {
    submitButton.disabled = false;
  }
});

refreshAll();
