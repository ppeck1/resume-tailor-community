"use strict";

const byId = id => document.getElementById(id);
const session = document.querySelector('meta[name="local-session"]').content;
const postingForm = byId("posting-form");
const roleForm = byId("role-form");
const factForm = byId("fact-form");
const identityForm = byId("identity-form");
const credentialForm = byId("credential-form");
const historyImportForm = byId("history-import-form");
const proposalForm = byId("proposal-form");
const styleForm = byId("style-form");
const workspacePath = new URLSearchParams(location.search).get("practice") === "1" ? "/practice" : "";
const categories = {
  required: "Required", preferred: "Nice to have", responsibility: "Job duty", hard_gate: "Must meet to apply",
};
const sectionNames = { licensure: "Licenses", education: "Education", experience: "Experience", projects: "Projects" };
const defaultSections = ["licensure", "education", "experience"];
const defaultStyle = { font: "Arial", heading_color: "#245760", body_color: "#26343e" };
const samplePosting = [
  "Northfield Co-op is looking for an Operations Coordinator to support our inventory team.",
  "",
  "Required qualifications:",
  "- Prepare weekly inventory reports in Excel.",
  "",
  "Preferred qualifications:",
  "- Experience with SQL.",
  "",
  "Hard gates:",
  "- Available to work onsite three days per week.",
].join("\n");

let state;
let page = "job";
let activeTerm;
let activeRole;
let editingProject = false;
let activeFact;
let activeCredential;
let termForNewFact;
let draggedSection;
let busy = false;
let reviewedProposal;
let scoreChange;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, className, action) {
  const item = node("button", text, className);
  item.type = "button";
  item.addEventListener("click", action);
  return item;
}

function link(text, path, className = "secondary") {
  const item = node("a", text, className);
  item.href = path;
  item.target = "_blank";
  item.rel = "noopener";
  return item;
}

function label(text, input, className) {
  const wrapper = node("label", undefined, className);
  if (text) input.setAttribute("aria-label", text);
  wrapper.append(text, input);
  return wrapper;
}

function newSelect(options, value, required = false) {
  const select = node("select");
  for (const [key, text] of options) {
    const option = node("option", text);
    option.value = key;
    select.append(option);
  }
  select.value = value;
  select.required = required;
  return select;
}

function toggleGroup(text, checked = false) {
  const input = node("input");
  input.type = "checkbox";
  input.checked = checked;
  const wrapper = label("", input, "check");
  wrapper.append(node("span", text));
  return [wrapper, input];
}

function showFeedback(text = "", error = false) {
  const message = byId("message");
  const warning = byId("error");
  message.hidden = error || !text;
  warning.hidden = !error || !text;
  message.textContent = error ? "" : text;
  warning.textContent = error ? text : "";
  if (error) warning.scrollIntoView({ block: "nearest" });
}

async function request(path, payload) {
  const options = payload ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Resume-Tailor-Session": session },
    body: JSON.stringify(payload),
  } : {};
  const response = await fetch(workspacePath + path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The action could not be completed.");
  return data;
}

async function perform(operation, confirmation, pending) {
  if (busy) return false;
  busy = true;
  showFeedback(pending);
  try {
    const updated = await operation();
    compareAlignment(state, updated);
    state = updated;
    renderPage();
    if (confirmation) showFeedback(confirmation);
    return true;
  } catch (error) {
    showFeedback(error.message, true);
    return false;
  } finally {
    busy = false;
  }
}

function compareAlignment(before, after) {
  const previous = before?.job.alignment;
  const current = after.job.alignment;
  const scope = result => result.rows.map(row => row.id + ":" + row.kind).sort().join("|");
  if (previous?.score == null || current?.score == null ||
      before.draft.application_id !== after.draft.application_id ||
      JSON.stringify(before.draft.posting) !== JSON.stringify(after.draft.posting) ||
      scope(previous) !== scope(current)) {
    scoreChange = undefined;
  } else if (previous.score !== current.score) {
    scoreChange = current.score - previous.score;
  }
}

function save(change, message) {
  if (!state) return Promise.resolve(false);
  const draft = structuredClone(state.draft);
  change(draft);
  return perform(() => request("/api/draft", { version: state.version, draft }), message);
}

function navigate(next) {
  if (!state) return;
  page = next;
  showFeedback();
  renderPage();
}

function renderPage() {
  for (const item of document.querySelectorAll("[data-page]")) {
    if (item.dataset.page === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  for (const item of document.querySelectorAll("[data-view]")) item.hidden = item.dataset.view !== page;
  byId("practice-guide").hidden = !state.practice;
  const currentApp = state.practice !== undefined;
  document.querySelector('[data-page="assistant"]').hidden = !currentApp;
  byId("new-project").hidden = !currentApp;
  byId("project-list").previousElementSibling.hidden = !currentApp;
  byId("project-list").hidden = !currentApp;
  identityForm.elements.portfolio.closest("label").hidden = !currentApp;
  byId("portfolio-hint").hidden = !currentApp;
  if (page === "job") renderJob();
  if (page === "history") renderHistory();
  if (page === "review") renderReview();
  if (page === "privacy") renderPrivacy();
}

function renderPrivacy() {
  byId("history-backup").href = workspacePath + "/history-backup.json";
  byId("storage-folder").textContent = state.storage_folder || "Open the latest app to see the folder path.";
  byId("history-backup").hidden = !state.draft.name || !state.storage_folder;
  const hint = byId("backup-hint");
  hint.hidden = !byId("history-backup").hidden;
  hint.textContent = state.storage_folder ? "Save your name in Career history first."
    : "Open the latest app to download a history backup.";
}

function rowButton(title, detail, active, onClick, tone = "") {
  const item = button("", "term-row", onClick);
  item.setAttribute("aria-pressed", String(active));
  item.append(node("strong", title), node("span", detail, ["row-meta", tone].filter(Boolean).join(" ")));
  return item;
}

function renderJob() {
  const recent = byId("recent-releases-box");
  recent.hidden = Boolean(state.practice);
  if (recent.open && !recent.hidden) loadRecentReleases();
  const { draft, job } = state;
  const hasPosting = Boolean(draft.posting.text);
  byId("job-title").textContent = draft.posting.title || "Tailor to a job";
  byId("job-subtitle").textContent = draft.posting.employer || "Start with the full job posting.";
  byId("posting-summary").textContent = hasPosting ? "Edit posting text" : "Paste or drop a job posting";
  byId("open-review").hidden = !hasPosting;
  byId("open-alignment").hidden = !hasPosting || !job.alignment;
  byId("open-practice").hidden = state.practice !== false;
  byId("new-application-box").hidden = state.practice === undefined || (!hasPosting && !state.practice);
  byId("new-application-title").textContent = state.practice ? "Restart the practice application" : "Start a new application";
  byId("start-application").textContent = state.practice ? "Reset the practice application" : "Start with a blank posting";
  byId("keep-selection-label").hidden = Boolean(state.practice);
  if (state.practice) byId("new-application-note").textContent = "Start over with the fictional posting and history.";
  byId("job-work").hidden = !hasPosting;
  byId("copy-terms").disabled = !Object.keys(draft.links).length;

  const needle = byId("keyword-filter").value.trim().toLowerCase();
  const rows = [...job.unresolved, ...job.terms].filter(item => item.quote.toLowerCase().includes(needle))
    .sort((a, b) => a.start - b.start);
  if (!rows.some(item => item.id === activeTerm)) activeTerm = rows[0]?.id;
  const list = byId("keyword-list");
  list.replaceChildren();
  if (job.federal.length) list.append(node("p", "Federal posting. This application requires manual review.", "notice warning"));
  if (!rows.length) list.append(node("p", needle ? "No posting terms match your search." :
    "Add a line from the posting to get started.", "hint"));
  for (const item of rows) {
    const linked = Boolean(draft.links[item.id]);
    const gateAnswer = draft.gates[item.id]?.outcome;
    let status = linked ? "Linked to your experience" : "No bullet linked";
    if (item.kind === "hard_gate") {
      status = { met: "Answer recorded", unmet: "Unmet", unknown: "Unknown", not_applicable: "Needs condition review" }[gateAnswer] || "Your answer needed";
    }
    const detail = item.kind ? categories[item.kind] + " · " + status : "Needs your review";
    list.append(rowButton(item.quote, detail, item.id === activeTerm, () => {
      activeTerm = item.id;
      renderJob();
      byId("keyword-detail").querySelector("h2")?.focus();
    }, linked ? "linked" : !item.kind || item.kind === "hard_gate" ? "warning" : ""));
  }
  renderTerm(rows.find(item => item.id === activeTerm));
}

async function loadRecentReleases() {
  const list = byId("recent-releases");
  list.replaceChildren(node("p", "Checking saved downloads…", "muted"));
  try {
    const {releases} = await request("/api/recent-releases");
    if (!releases.length) {
      list.replaceChildren(node("p", "Your verified downloads will appear here after you approve a résumé."));
      return;
    }
    list.replaceChildren();
    for (const release of releases) {
      const item = node("article", undefined, "stack");
      const date = new Date(release.approved_at).toLocaleDateString();
      item.append(node("h3", [release.title, release.employer].join(" · ")),
        node("p", "Approved " + date, "muted"));
      const links = node("div", undefined, "actions wrap");
      for (const [format, name] of [["pdf", "PDF"], ["docx", "Word"], ["txt", "text"]]) {
        if (release.formats.includes(format)) links.append(link("Download " + name, filePath("release", release.id, format)));
      }
      item.append(links);
      list.append(item);
    }
  } catch (error) {
    list.replaceChildren(node("p", error.message));
  }
}

function renderTerm(term) {
  const box = byId("keyword-detail");
  box.replaceChildren();
  const heading = node("h2", term?.kind ? categories[term.kind] : term ? "What is this asking for?" : "Job requirements");
  heading.tabIndex = -1;
  box.append(heading);
  if (!term) {
    box.append(node("p", "Select or add a posting passage to link it to your experience.", "hint"));
    return;
  }
  const excerpt = node("div");
  excerpt.append(node("p", "Exact wording from the posting", "caption"), node("blockquote", term.quote));
  box.append(excerpt);
  const sourceId = term.source_id || term.id;
  const classification = state.draft.classifications[sourceId];
  if (!term.kind || !state.draft.manual_terms.some(item => item.id === term.id)) {
    const details = node("details");
    details.open = !term.kind;
    details.append(node("summary", term.kind ? "Change the type" : "Choose a type"));
    const select = newSelect([["", "Choose a category"], ...Object.entries(categories), ["context", "Context only"]],
                             classification?.kind || term.kind || "", true);
    const reason = node("input");
    reason.maxLength = 400;
    const reasonField = label("Why is it context?", reason);
    const updateReason = () => { reasonField.hidden = select.value !== "context"; reason.required = !reasonField.hidden; };
    reason.value = classification?.reason || "";
    select.addEventListener("change", updateReason);
    updateReason();
    const form = node("form", undefined, "manual-term");
    const submit = node("button", "Save type", "secondary");
    submit.type = "submit";
    form.append(label("Type", select), reasonField, submit);
    form.addEventListener("submit", event => {
      event.preventDefault();
      save(draft => {
        const changesKind = draft.classifications[sourceId]?.kind !== select.value;
        draft.classifications[sourceId] = { kind: select.value, reason: reason.value.trim() };
        if (changesKind) delete draft.gates[term.id];
        if (select.value === "context") delete draft.links[term.id];
      }, "Requirement type saved.");
    });
    details.append(form);
    box.append(details);
  }
  if (!term.kind) return;
  if (term.kind === "hard_gate") box.append(button("Answer this requirement", "secondary", () => navigate("review")));
  const drafts = state.draft;
  const selected = drafts.links[term.id] || "";
  const choices = [["", "Choose a résumé bullet"], ...drafts.facts.map(fact => [fact.id, state.fact_text[fact.id]])];
  const select = newSelect(choices, selected, true);
  const [includeLabel, include] = toggleGroup("Include this bullet in the draft", !selected || drafts.selected.includes(selected));
  const updateIncluded = () => {
    include.checked = !drafts.links[term.id] || drafts.selected.includes(select.value);
  };
  select.addEventListener("change", updateIncluded);
  const controls = node("div", undefined, "actions");
  const form = node("form");
  const submit = node("button", "Link this bullet", "primary");
  submit.type = "submit";
  submit.disabled = !drafts.facts.length;
  controls.append(submit, button("Add experience", "secondary", () => {
    termForNewFact = term.id;
    activeFact = undefined;
    activeRole = drafts.roles[0]?.id || drafts.projects?.[0]?.id;
    editingProject = Boolean(activeRole && !drafts.roles.length);
    fillRoleForm();
    fillFactForm();
    navigate("history");
    (activeRole ? factForm.elements.action : roleForm.elements.title).focus();
  }));
  if (selected) controls.append(button("Unlink", "quiet", () => save(draft => {
    delete draft.links[term.id];
    if (draft.gates[term.id]?.basis === "approved_evidence") delete draft.gates[term.id];
  }, "Link removed.")));
  form.append(label("Your résumé bullet", select), includeLabel, controls);
  form.addEventListener("submit", event => {
    event.preventDefault();
    save(draft => {
      const previous = draft.links[term.id];
      draft.links[term.id] = select.value;
      if (previous !== select.value && draft.gates[term.id]?.basis === "approved_evidence") delete draft.gates[term.id];
      if (include.checked && !draft.selected.includes(select.value)) draft.selected.push(select.value);
      if (!include.checked) draft.selected = draft.selected.filter(id => id !== select.value);
    }, "Bullet linked to the posting.");
  });
  if (selected) box.append(node("p", state.fact_text[selected], "callout"));
  box.append(form);
}

function sortedRoles(roles) {
  return [...roles].sort((a, b) =>
    Number(b.end === null) - Number(a.end === null) ||
    (b.end || "").localeCompare(a.end || "") || b.start.localeCompare(a.start) || b.id.localeCompare(a.id));
}

function renderHistory() {
  const { draft } = state;
  const order = sortedRoles(draft.roles);
  const roles = byId("role-list");
  roles.replaceChildren();
  if (!order.length) roles.append(node("p", "Add a role and something you did there.", "hint"));
  const projects = byId("project-list");
  projects.replaceChildren();
  const selectSubject = (subject, project) => {
    activeRole = subject.id;
    activeFact = undefined;
    editingProject = project;
    fillRoleForm();
    fillFactForm();
    renderHistory();
  };
  for (const role of order) roles.append(rowButton(role.title,
    [role.organization, role.start + " – " + (role.end || "Present")].join(" · "),
    role.id === activeRole, () => selectSubject(role, false)));
  for (const project of draft.projects || []) projects.append(rowButton(project.title,
    project.kind === "community" ? "Community work" : "Project", project.id === activeRole,
    () => selectSubject(project, true)));
  if (!projects.children.length) projects.append(node("p", "Add work you want to show outside your job history.", "hint"));
  const role = (editingProject ? draft.projects || [] : draft.roles).find(item => item.id === activeRole);
  const title = editingProject ? "project" : "role";
  byId("role-form-title").textContent = role ? "Edit " + title : "Add a " + title;
  byId("subject-title-label").textContent = editingProject ? "Project title" : "Role title";
  byId("save-role").textContent = "Save " + title;
  byId("remove-role").textContent = "Remove " + title;
  byId("remove-role").hidden = !role;
  byId("role-evidence").hidden = !role;
  byId("remove-fact").hidden = !activeFact;
  byId("save-fact").textContent = termForNewFact ? "Save and link this bullet" : "Save bullet";
  const linkedTerm = state.job.terms.find(term => term.id === termForNewFact);
  byId("link-context").hidden = !linkedTerm;
  byId("link-context").textContent = linkedTerm ? "Link to: " + linkedTerm.quote : "";
  const facts = byId("fact-list");
  facts.replaceChildren();
  for (const fact of draft.facts.filter(item => item.role_id === activeRole)) {
    const item = node("div", undefined, "fact-row");
    const [wrapper, check] = toggleGroup("Include in this résumé", draft.selected.includes(fact.id));
    check.addEventListener("change", () => chooseFact(fact.id, check.checked));
    const edit = button("Edit", "quiet", () => { activeFact = fact.id; fillFactForm(); renderHistory(); factForm.elements.action.focus(); });
    item.append(node("p", state.fact_text[fact.id]), wrapper, edit);
    facts.append(item);
  }
  renderCredentials();
}

function chooseFact(id, included) {
  return save(draft => {
    if (included && !draft.selected.includes(id)) draft.selected.push(id);
    if (!included) draft.selected = draft.selected.filter(value => value !== id);
  });
}

function fillRoleForm() {
  const role = (editingProject ? state.draft.projects || [] : state.draft.roles).find(item => item.id === activeRole);
  roleForm.reset();
  if (role) {
    for (const field of editingProject ? ["title", "kind", "url"] : ["title", "organization", "start", "end"]) {
      roleForm.elements[field].value = role[field] || "";
    }
  }
  for (const item of roleForm.querySelectorAll("[data-employment], [data-project]")) {
    item.hidden = editingProject !== item.hasAttribute("data-project");
    item.querySelector("input, select").disabled = item.hidden;
  }
  roleForm.elements.current.checked = Boolean(!editingProject && role && role.end === null);
  reflectCurrent();
}

function reflectCurrent() {
  roleForm.elements.end.disabled = editingProject || roleForm.elements.current.checked;
}

function fillFactForm() {
  const fact = state.draft.facts.find(item => item.id === activeFact);
  factForm.reset();
  if (fact) for (const field of ["action", "tool", "result"]) factForm.elements[field].value = fact[field];
}

function fillIdentityForm() {
  identityForm.elements.name.value = state.draft.name;
  identityForm.elements.contacts.value = state.draft.contacts.join("\n");
  identityForm.elements.portfolio.value = state.draft.portfolio || "";
}

function renderCredentials() {
  const list = byId("credential-list");
  list.replaceChildren();
  for (const credential of state.draft.credentials) {
    const item = node("div", undefined, "fact-row");
    const [wrapper, check] = toggleGroup("Include in this résumé", state.draft.selected_credentials.includes(credential.id));
    check.addEventListener("change", () => save(draft => {
      const included = draft.selected_credentials.filter(id => id !== credential.id);
      draft.selected_credentials = check.checked ? [...included, credential.id] : included;
    }));
    const edit = button("Edit", "quiet", () => {
      activeCredential = credential.id;
      credentialForm.elements.kind.value = credential.kind;
      credentialForm.elements.text.value = credential.text;
      byId("save-credential").textContent = "Save credential";
      credentialForm.elements.text.focus();
    });
    const remove = button("Remove", "quiet", () => {
      if (!confirm("Remove this credential from your career history?")) return;
      save(draft => {
        draft.credentials = draft.credentials.filter(item => item.id !== credential.id);
        draft.selected_credentials = draft.selected_credentials.filter(id => id !== credential.id);
        for (const [key, answer] of Object.entries(draft.gates)) {
          if (answer.reference === credential.id) delete draft.gates[key];
        }
      }).then(saved => { if (saved && activeCredential === credential.id) resetCredential(); });
    });
    item.append(node("p", credential.text), wrapper, edit, remove);
    list.append(item);
  }
}

function resetCredential() {
  activeCredential = undefined;
  credentialForm.reset();
  byId("save-credential").textContent = "Add credential";
}

function pruneFacts(draft, ids) {
  draft.selected = draft.selected.filter(id => !ids.has(id));
  for (const [key, id] of Object.entries(draft.links)) if (ids.has(id)) delete draft.links[key];
  for (const [key, answer] of Object.entries(draft.gates)) if (ids.has(answer.reference)) delete draft.gates[key];
}

function gateForm(term) {
  const answer = state.draft.gates[term.id] || {};
  const details = node("details", undefined, "gate");
  details.id = "must-meet-" + term.id;
  details.open = !answer.outcome;
  details.append(node("summary", term.quote + (answer.outcome ? " · " + { met:"Answered", unmet:"Unmet", unknown:"Unknown", not_applicable:"Condition reviewed" }[answer.outcome] : "")));
  const form = node("form", undefined, "manual-term");
  const outcome = newSelect([["", "Choose an answer"], ["met", "I meet this condition"], ["unmet", "I do not meet it"],
                             ["unknown", "I’m not sure"], ["not_applicable", "A stated condition makes it inapplicable"]],
                            answer.outcome || "", true);
  const methods = [
    ["candidate_attestation", "My direct answer"], ["approved_evidence", "A career evidence bullet"],
    ["approved_credential", "Education or license record"], ["reviewer_assessment", "Assessment of a stated condition"],
  ];
  const basis = newSelect(methods, answer.basis || (term.credential_kind ? "approved_credential" : "candidate_attestation"));
  const branch = newSelect([["", "Choose an alternative"], ...term.alternatives.map(item =>
    [item.id, item.quote + (item.kind === "manual_compound" ? " (manual review)" : "")])],
                           answer.alternative_id || "");
  const branchLabel = label("Which option in the posting do you meet?", branch);
  branchLabel.hidden = !term.alternatives.length;
  const reference = newSelect([["", "Choose a record"]], "");
  const referenceLabel = label("Supporting record", reference);
  const reason = node("input");
  const reasonLabel = label("Why?", reason);
  const manual = node("p", "This option needs manual review. Choose “I’m not sure” to keep the question open.", "notice warning");
  const associateRnNote = node("p", "Choose your associate degree in nursing. Save your RN license answer separately.", "hint");
  reason.value = answer.rationale || "";
  reason.maxLength = 400;
  reason.placeholder = "What supports your answer?";
  const update = () => {
    const current = reference.value || answer.reference || state.draft.links[term.id] || "";
    const isMet = outcome.value === "met";
    const chosen = isMet ? term.alternatives.find(item => item.id === branch.value) : null;
    const manualRoute = chosen?.kind === "manual_compound";
    if (outcome.value === "not_applicable") basis.value = "reviewer_assessment";
    if (chosen?.kind === "education") basis.value = "approved_credential";
    if (chosen?.kind === "experience") basis.value = "approved_evidence";
    const choices = basis.value === "approved_evidence"
      ? state.draft.facts.map(fact => [fact.id, state.fact_text[fact.id]])
      : basis.value === "approved_credential"
        ? state.draft.credentials.filter(item => {
          const kind = chosen?.kind === "education" ? "education" : term.credential_kind;
          return !kind || item.kind === kind;
        })
          .map(item => [item.id, item.text]) : [];
    reference.replaceChildren(...newSelect([["", "Choose a record"], ...choices], current).children);
    reference.value = choices.some(([id]) => id === current) ? current : "";
    referenceLabel.hidden = !isMet || manualRoute || !["approved_credential", "approved_evidence"].includes(basis.value);
    reference.required = !referenceLabel.hidden;
    branchLabel.hidden = !isMet || !term.alternatives.length;
    branch.required = !branchLabel.hidden;
    basis.disabled = !isMet || Boolean(term.alternatives.length);
    branch.setCustomValidity(manualRoute ? manual.textContent : "");
    manual.hidden = !manualRoute;
    associateRnNote.hidden = !chosen?.requires_rn_license;
    const credentialAnswer = isMet && !manualRoute && basis.value === "approved_credential";
    const reasonText = credentialAnswer ? "Note (optional)" : "Why?";
    reasonLabel.firstChild.textContent = reasonText;
    reason.setAttribute("aria-label", reasonText);
    reason.placeholder = credentialAnswer ? "Add a note if needed" : "What supports your answer?";
    reason.required = (isMet && !credentialAnswer) || outcome.value === "not_applicable";
  };
  basis.addEventListener("change", update);
  branch.addEventListener("change", update);
  outcome.addEventListener("change", update);
  update();
  const submit = node("button", "Save answer", "secondary");
  submit.type = "submit";
  form.append(label("Your answer", outcome), branchLabel, manual, associateRnNote, label("How do you know?", basis),
    referenceLabel, reasonLabel, submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    save(draft => {
      const chosenBasis = outcome.value === "not_applicable" ? "reviewer_assessment" : basis.value;
      const referenceId = referenceLabel.hidden ? "" : reference.value;
      const credentialAnswer = outcome.value === "met" && chosenBasis === "approved_credential" && referenceId;
      draft.gates[term.id] = {
        outcome: outcome.value, basis: chosenBasis, reference: referenceId,
        rationale: reason.value.trim() || (credentialAnswer ? "I checked the selected credential against the posting." : ""),
        alternative_id: branchLabel.hidden ? null : branch.value || null,
      };
      if (chosenBasis === "approved_evidence" && reference.value && outcome.value === "met") draft.links[term.id] = reference.value;
    }, "Answer saved.");
  });
  details.append(form);
  return details;
}

function filePath(stage, id, format) {
  return workspacePath + ["/files", stage, id, format].join("/");
}

function reviewList(title, bullets, parent) {
  if (!bullets.length) return;
  const section = node("section");
  const list = node("ul", undefined, "review-list");
  list.append(...bullets.map(text => node("li", text)));
  section.append(node("h3", title), list);
  parent.append(section);
}

function saveLayout(order, focusSection) {
  if (order.join() === state.draft.section_order.join()) return;
  save(draft => { draft.section_order = order; }, "Layout saved. Make a new preview to check it.").then(saved => {
    if (saved && focusSection) byId("layout-" + focusSection)?.querySelector("button:not(:disabled)")?.focus();
  });
}

function layoutOrder(draft) {
  const order = draft.section_order || defaultSections;
  return draft.projects?.length && !order.includes("projects") ? [...order, "projects"] : order;
}

function moveSection(section, position) {
  const order = [...layoutOrder(state.draft)];
  const source = order.indexOf(section);
  if (source < 0 || position < 0 || position >= order.length || source === position) return;
  order.splice(source, 1);
  order.splice(position, 0, section);
  saveLayout(order, section);
}

function renderLayout(draft) {
  const box = byId("layout-box");
  const list = byId("section-order");
  box.hidden = !draft.section_order;
  list.replaceChildren();
  if (box.hidden) return;
  const order = layoutOrder(draft);
  for (const [index, section] of order.entries()) {
    const row = node("li");
    row.id = "layout-" + section;
    row.draggable = true;
    const name = node("div");
    name.append(node("strong", sectionNames[section]));
    const present = section === "experience" || section === "projects"
      ? (section === "experience" ? draft.roles : draft.projects || []).some(
        subject => draft.facts.some(fact => fact.role_id === subject.id && draft.selected.includes(fact.id)))
      : draft.credentials.some(item => item.kind === section && draft.selected_credentials.includes(item.id));
    if (!present) name.append(node("span", "— empty", "hint"));
    const actions = node("div", undefined, "actions");
    const up = button("Move up", "quiet", () => moveSection(section, index - 1));
    const down = button("Move down", "quiet", () => moveSection(section, index + 1));
    up.setAttribute("aria-label", "Move " + sectionNames[section] + " up");
    down.setAttribute("aria-label", "Move " + sectionNames[section] + " down");
    up.disabled = index === 0;
    down.disabled = index === order.length - 1;
    actions.append(up, down);
    row.append(name, actions);
    row.addEventListener("dragstart", event => {
      draggedSection = section;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", sectionNames[section]);
    });
    row.addEventListener("dragover", event => {
      if (!draggedSection || draggedSection === section) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      row.classList.add("drag-target");
    });
    row.addEventListener("dragleave", event => {
      if (!row.contains(event.relatedTarget)) row.classList.remove("drag-target");
    });
    row.addEventListener("drop", event => {
      if (!draggedSection) return;
      event.preventDefault();
      row.classList.remove("drag-target");
      moveSection(draggedSection, index);
    });
    row.addEventListener("dragend", () => {
      draggedSection = undefined;
      for (const highlighted of list.querySelectorAll(".drag-target")) highlighted.classList.remove("drag-target");
    });
    list.append(row);
  }
}

function renderWorkingResume(left, draft) {
  left.classList.add("working-layout");
  left.style.setProperty("--resume-font", draft.style?.font || defaultStyle.font);
  left.style.setProperty("--resume-heading", draft.style?.heading_color || "#172831");
  left.style.setProperty("--resume-body", draft.style?.body_color || "#26343E");
  left.append(node("p", "Working draft", "caption"), node("h2", draft.name || "Your name", "sheet-heading"));
  const contacts = [...new Set([...draft.contacts, draft.portfolio].filter(Boolean))];
  if (contacts.length) left.append(node("p", contacts.join(" / "), "muted"));
  if (!draft.selected.length) left.append(node("p", "Choose a résumé bullet from the keyword bank or Career history.", "hint"));
  for (const kind of layoutOrder(draft)) {
    if (kind !== "experience" && kind !== "projects") {
      const credentials = draft.credentials.filter(item => item.kind === kind && draft.selected_credentials.includes(item.id));
      reviewList(sectionNames[kind], credentials.map(item => item.text), left);
      continue;
    }
    const projects = draft.projects || [];
    const chosen = draft.selected.map(id => draft.facts.find(fact => fact.id === id));
    const groups = kind === "experience" ? [["Experience", sortedRoles(draft.roles)]] :
      [...new Set(chosen.map(fact => projects.find(item => item.id === fact.role_id)?.kind).filter(Boolean))].map(group => [
        group === "project" ? "Selected Projects" : "Community Work",
        [...new Set(chosen.map(fact => projects.find(item => item.id === fact.role_id && item.kind === group)).filter(Boolean))],
      ]);
    for (const [heading, subjects] of groups) {
      const visible = subjects.filter(subject => chosen.some(fact => fact.role_id === subject.id));
      if (!visible.length) continue;
      left.append(node("h3", heading));
      for (const role of visible) {
        const entry = node("div", undefined, "resume-role");
        entry.append(node("h3", role.title));
        if (kind === "experience") entry.append(node("p", role.organization + " · " + role.start + " – " + (role.end || "Present"), "hint"));
        else if (role.url) entry.append(node("p", role.url, "hint"));
        const list = node("ul");
        list.append(...chosen.filter(fact => fact.role_id === role.id).map(fact => node("li", state.fact_text[fact.id])));
        entry.append(list);
        left.append(entry);
      }
    }
  }
}

function openJobTerm(id, suggestion) {
  byId("keyword-filter").value = "";
  activeTerm = id;
  navigate("job");
  const detail = byId("keyword-detail");
  const select = suggestion && detail.querySelector('select[aria-label="Your résumé bullet"]');
  if (select) {
    select.value = suggestion;
    select.dispatchEvent(new Event("change"));
    select.focus();
  } else {
    detail.querySelector("h2")?.focus();
  }
}

function alignmentSuggestion(row, draft) {
  const item = node("div", undefined, "alignment-item");
  item.append(node("p", categories[row.kind], "caption"), node("p", row.quote));
  if (row.linked) {
    const text = state.fact_text[row.linked];
    item.append(node("p", "Linked bullet: " + text, "muted"));
    if (draft.selected.some(id => state.fact_text[id] === text)) {
      item.append(node("p", "The same wording is already included for another entry. Check which bullet you want to use.", "hint"),
        button("Review bullet choices", "secondary", () => openJobTerm(row.id)));
    } else {
      item.append(button("Include linked bullet", "secondary", async () => {
        if (await chooseFact(row.linked, true)) byId("alignment-summary").focus();
      }));
    }
  } else if (row.cues.length) {
    for (const cue of row.cues) {
      const hint = node("div", undefined, "callout");
      hint.append(node("p", "Saved bullet also mentions " + cue.tool + ". Check whether it supports the full requirement.", "hint"),
        node("p", state.fact_text[cue.id]),
        button("Review this match", "quiet", () => openJobTerm(row.id, cue.id)));
      item.append(hint);
    }
  } else {
    item.append(node("p", "Link a saved bullet or add experience you can confirm.", "hint"),
      button("Find a supporting bullet", "secondary", () => openJobTerm(row.id)));
  }
  return item;
}

function renderAlignmentGates(content, gates) {
  if (!gates.length) return;
  const pending = gates.filter(gate => !["met", "not_applicable"].includes(gate.outcome));
  const section = node("div", undefined, "alignment-gates");
  section.append(node("h3", "Must-meet questions"),
    node("p", (gates.length - pending.length) + " of " + gates.length + " answered as met or inapplicable. These answers are separate from the score.", "hint"));
  if (pending.length) {
    const list = node("ul", undefined, "review-list");
    list.append(...pending.map(gate => node("li", gate.quote + (gate.outcome === "unmet" ? " — Unmet" : " — Needs an answer"))));
    section.append(list);
    section.append(button("Go to must-meet questions", "secondary", () => {
      const controls = byId("review-controls");
      const target = byId("must-meet-" + pending[0].id)?.querySelector("summary") || controls;
      if (target === controls) controls.tabIndex = -1;
      target.focus();
      target.scrollIntoView({block: "nearest"});
    }));
  }
  content.append(section);
}

function renderAlignment(draft, job) {
  const box = byId("alignment-box");
  const content = byId("alignment-content");
  const alignment = job.alignment;
  box.hidden = !draft.posting.text || !alignment;
  content.replaceChildren();
  if (box.hidden) return;
  const { score, totals, rows, gates } = alignment;
  const improvements = rows.filter(row => !row.included)
    .sort((a, b) => Number(b.kind === "required") - Number(a.kind === "required") ||
      Number(Boolean(b.linked)) - Number(Boolean(a.linked)));
  const next = improvements.length ? alignmentSuggestion(improvements[0], draft) : null;
  byId("alignment-summary").textContent = score === null ? "Job alignment" : "Job alignment · " + score + "%";
  if (score !== null) {
    const meter = node("meter");
    meter.min = 0;
    meter.max = 100;
    meter.value = score;
    meter.setAttribute("aria-label", "Job alignment based on linked résumé bullets");
    const progress = node("div", undefined, "alignment-progress");
    progress.append(meter, node("p", score + "%", "alignment-number"));
    if (scoreChange !== undefined) {
      progress.append(node("p", (scoreChange > 0 ? "+" : "−") + Math.abs(scoreChange) + " points from your last score change", "hint"));
    }
    content.append(progress);
    const required = totals.required;
    if (required.total) {
      const noun = required.total === 1 ? "required item" : "required items";
      const verb = required.included === 1 ? "has" : "have";
      content.append(node("p", `${required.included} of ${required.total} ${noun} ${verb} a linked bullet in this résumé.`));
    }
    const counts = node("ul", undefined, "alignment-counts");
    for (const [kind, count] of Object.entries(totals)) {
      if (kind !== "required" && count.total) {
        counts.append(node("li", categories[kind] + " · " + count.included + " of " + count.total + " included"));
      }
    }
    if (counts.children.length) content.append(counts);
    content.append(node("p",
      "To raise the score, link a bullet to the job posting and include it in this résumé. Suggested matches count after you link them. Required items count twice.", "hint"));
    if (next) {
      const action = node("div", undefined, "actions");
      action.append(button(improvements[0].kind === "required" ? "Review the next required gap" : "Review the next suggestion",
        "secondary", () => {
          next.tabIndex = -1;
          next.focus();
        }));
      content.append(action);
    }
  } else {
    content.append(node("p", "There are no scored requirements or duties yet. Review the posting in the keyword bank."));
  }
  if (job.unresolved.length) {
    const review = node("div", undefined, "actions wrap");
    const label = job.unresolved.length === 1 ? "One posting passage still needs your review."
      : job.unresolved.length + " posting passages still need your review.";
    review.append(node("p", label),
      button("Review posting passages", "secondary", () => openJobTerm(job.unresolved[0].id)));
    content.append(review);
  }
  renderAlignmentGates(content, gates);
  if (!next) return;
  content.append(node("h3", "Ways to improve alignment"), next,
    ...improvements.slice(1, 3).map(row => alignmentSuggestion(row, draft)));
  if (improvements.length > 3) {
    const rest = node("details");
    rest.append(node("summary", "Show " + (improvements.length - 3) + " more items"),
      ...improvements.slice(3).map(row => alignmentSuggestion(row, draft)));
    content.append(rest);
  }
}

function renderStyle(draft) {
  styleForm.hidden = !draft.style || !state.font_choices;
  if (styleForm.hidden) return;
  const style = draft.style;
  const choices = [...new Set([...state.font_choices, style.font])];
  styleForm.elements.font.replaceChildren(...newSelect(choices.map(font => [font, font]), style.font).children);
  styleForm.elements.font.value = style.font;
  for (const key of ["heading_color", "body_color"]) {
    styleForm.elements[key].value = style[key] || defaultStyle[key];
  }
}

function renderPageFit(right, draft, job, review) {
  const word = review.state === "word_too_long";
  const pages = word ? review.word_pages : review.pdf_pages;
  const observed = word && pages === 3 ? "3 or more" : pages;
  right.append(node("h2", word ? "The Word preview is too long" : "Your résumé is too long"),
    node("p", (word ? "Word showed " : "The PDF needs ") + observed + " pages. Your limit is " + review.page_limit +
      ". Your choices are still saved."));
  if (pages === 2 && review.page_limit === 1) {
    right.append(button("Use two pages", "secondary", () => save(next => {
      next.page_limit = 2;
    }, "Two-page limit saved. Make a new preview to check it.")));
  }
  if (word) {
    const actions = node("div", undefined, "actions wrap");
    actions.append(link("Open Word preview", filePath("preview", review.id, "docx")),
      button("Return to the Word page check", "quiet", () => updateWordFit(review, null)));
    right.append(actions);
  }
  const form = node("form");
  form.append(node("p", "Keep the details that best support this job. Anything you uncheck stays in Career history."));
  const linked = new Set();
  const required = new Set();
  const gateBullets = new Set();
  const gateCredentials = new Set();
  for (const term of job.terms) {
    const bullet = draft.links[term.id];
    if (bullet) {
      linked.add(bullet);
      if (term.kind === "required") required.add(bullet);
    }
    const answer = draft.gates[term.id];
    if (term.kind === "hard_gate" && answer?.outcome === "met") {
      if (answer.basis === "approved_evidence") gateBullets.add(answer.reference);
      if (answer.basis === "approved_credential") gateCredentials.add(answer.reference);
    }
  }
  const suggestions = draft.selected.filter(id => !linked.has(id) && !gateBullets.has(id))
    .sort((a, b) => state.fact_text[b].length - state.fact_text[a].length);
  const first = new Set(suggestions);
  const bullets = new Map();
  const credentials = new Map();
  function addGroup(heading, items) {
    if (!items.length) return;
    const group = node("fieldset", undefined, "trim-group");
    const list = node("div", undefined, "trim-items");
    group.append(node("legend", heading), list);
    for (const [id, text, boxes] of items) {
      const [wrapper, input] = toggleGroup(text, true);
      const row = node("div");
      row.append(wrapper);
      const notes = [];
      const isBullet = boxes === bullets;
      if (isBullet && required.has(id)) notes.push("Linked to a required qualification");
      else if (isBullet && linked.has(id) && !gateBullets.has(id)) notes.push("Linked to the posting");
      if ((isBullet ? gateBullets : gateCredentials).has(id)) notes.push("Supports a must-meet answer");
      if (notes.length) {
        const note = node("p", notes.join(" · "), "hint trim-note");
        note.id = "trim-note-" + (isBullet ? "bullet-" : "credential-") + id;
        input.setAttribute("aria-describedby", note.id);
        row.append(note);
      }
      boxes.set(id, input);
      list.append(row);
    }
    form.append(group);
  }
  addGroup("Consider leaving these out", suggestions.map(id => [id, state.fact_text[id], bullets]));
  addGroup("Other selected items", [
    ...draft.selected.filter(id => !first.has(id)).map(id => [id, state.fact_text[id], bullets]),
    ...draft.selected_credentials.map(id => [id, draft.credentials.find(item => item.id === id).text, credentials]),
  ]);
  const submit = node("button", "Save shorter selection", "primary");
  submit.type = "submit";
  form.append(submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    if ([...bullets.values(), ...credentials.values()].every(input => input.checked)) {
      showFeedback("Uncheck at least one item to shorten the résumé.", true);
      return;
    }
    save(next => {
      next.selected = next.selected.filter(id => bullets.get(id).checked);
      next.selected_credentials = next.selected_credentials.filter(id => credentials.get(id).checked);
    }, "Shorter selection saved. Make a new preview to check the page count.");
  });
  right.append(form);
}

function updateWordFit(review, pages) {
  return perform(() => request("/api/word-fit", {
    version: state.version, preview_sha256: review.preview_sha256, pages,
  }), pages ? "Choose what to leave out, then make a fresh preview." : "Check the total page count in Word again.");
}

function renderDownloads(left, right, review) {
  const practice = state.practice;
  left.append(node("h2", practice ? "Practice downloads ready" : "PDF ready to upload"),
    node("p", practice ? "These files contain fictional details." : "Use this PDF for your application."));
  if (review.pdf_name) left.append(node("p", review.pdf_name, "download-filename"));
  const downloads = node("div", undefined, "actions");
  downloads.append(link("Download PDF", filePath("release", review.id, "pdf"), "primary"));
  left.append(downloads);
  if (!review.formats.includes("docx")) return;
  right.append(node("h2", "Other file formats"),
    node("p", "Use Word if the employer asks for a Word file.", "muted"));
  const alternatives = node("div", undefined, "actions");
  alternatives.append(link("Download Word", filePath("release", review.id, "docx")),
    link("Download text", filePath("release", review.id, "txt"), "quiet"));
  right.append(alternatives);
}

function renderReview() {
  const {draft, job, review} = state;
  byId("review-subtitle").textContent = [draft.posting.title, draft.posting.employer].filter(Boolean).join(" · ");
  byId("page-limit").value = String(draft.page_limit);
  byId("export-mode").value = draft.export_mode;
  renderLayout(draft);
  renderStyle(draft);
  renderAlignment(draft, job);
  const left = byId("resume-view"), right = byId("review-controls");
  left.classList.remove("working-layout");
  left.replaceChildren();
  right.replaceChildren();
  if (review?.state === "released") {
    renderDownloads(left, right, review);
    return;
  }
  if (review?.state === "preview") {
    const includesWord = review.formats.includes("docx");
    left.append(node("h2", "Exact résumé preview"));
    left.append(node("p", "Review these copies. Use the final downloads after approval.", "muted"));
    const paths = node("div", undefined, "actions");
    const pdf = filePath("preview", review.id, "pdf");
    paths.append(link("Open PDF preview", pdf));
    if (includesWord) paths.append(link("Open Word preview", filePath("preview", review.id, "docx")));
    const preview = node("iframe");
    preview.title = "Exact PDF preview";
    preview.src = pdf;
    left.append(paths, preview);
    right.append(node("h2", includesWord ? "Check the Word page count" : "Check the PDF"),
      node("p", "The PDF has " + review.pdf_pages + (review.pdf_pages === 1 ? " page." : " pages.")));
    if (includesWord) right.append(node("p", "Open the Word preview in Microsoft Word. Find the total at the bottom of the window. If it says “Page 1 of 2,” choose 2 pages below."));
    reviewList("Job requirements you left out", review.required_gaps, right);
    reviewList("Nice-to-haves you left out", review.preferred_gaps, right);
    const form = node("form");
    const [gapLabel, gap] = toggleGroup("I understand my résumé leaves out the listed job requirements.");
    if (review.required_gaps.length) { gap.required = true; form.append(gapLabel); }
    const pages = newSelect([["", "Choose the total shown in Word"], ["1", "1 page"], ["2", "2 pages"],
      ["3", "3 or more pages"]], "", true);
    if (includesWord) form.append(label("Pages shown in Word", pages));
    const [layoutLabel, layout] = toggleGroup("I checked the words, links, and layout in this preview.");
    layout.required = true;
    const submit = node("button", includesWord ? "Approve and make download files" : "Approve and make PDF", "primary");
    submit.type = "submit";
    const over = node("p", "Word shows more pages than your limit. Shorten the résumé and check a fresh preview.", "notice warning");
    over.setAttribute("role", "status");
    const trim = node("button", "Shorten résumé", "primary");
    trim.type = "submit";
    form.append(over, layoutLabel, submit, trim);
    const needsTrim = () => includesWord && Number(pages.value) > draft.page_limit;
    const syncWordCount = () => {
      const tooLong = needsTrim();
      over.hidden = trim.hidden = !tooLong;
      layoutLabel.hidden = submit.hidden = tooLong;
      layout.required = !tooLong;
      gap.required = Boolean(review.required_gaps.length) && !tooLong;
    };
    pages.addEventListener("change", syncWordCount);
    syncWordCount();
    form.addEventListener("submit", event => {
      event.preventDefault();
      if (needsTrim()) {
        updateWordFit(review, Number(pages.value));
        return;
      }
      perform(() => request("/api/release", {
        version: state.version, preview_sha256: review.preview_sha256, approved_layout: layout.checked,
        acknowledged_gaps: gap.checked, word_pages: includesWord ? Number(pages.value) : null,
      }), includesWord ? "PDF and Word exports verified." : "PDF verified.", "Verifying the final export…");
    });
    right.append(form);
    return;
  }

  renderWorkingResume(left, draft);
  if (review?.state === "too_long" || review?.state === "word_too_long") {
    renderPageFit(right, draft, job, review);
    return;
  }
  right.append(node("h2", "Before making a preview"));
  if (["unavailable", "release_unverified"].includes(review?.state)) {
    right.append(node("p", "The retained review cannot verify. Check the local sources or change a draft input to start a fresh review.", "notice warning"));
  }
  const requirements = [];
  if (!draft.posting.title || !draft.posting.employer || draft.posting.text.trim().length < 100) requirements.push("Paste the full posting and add the employer and job title.");
  if (draft.posting.text && (!job.terms.length || job.unresolved.length)) requirements.push("Review the lines marked in the keyword bank.");
  if (job.federal.length) requirements.push("This federal posting needs manual review.");
  if (!draft.name) requirements.push("Save your name in Career history.");
  if (!draft.selected.length) requirements.push("Choose at least one résumé bullet.");
  const gates = job.terms.filter(term => term.kind === "hard_gate");
  const unanswered = gates.some(term => !["met", "not_applicable"].includes(draft.gates[term.id]?.outcome));
  if (unanswered) requirements.push("Answer the must-meet questions below to continue.");
  reviewList("To do", requirements, right);
  for (const gate of gates) right.append(gateForm(gate));
  const form = node("form");
  const [jobLabel, reviewedJob] = toggleGroup("I checked what the job posting asks for.");
  const [evidenceLabel, reviewedEvidence] = toggleGroup("The selected work history and my contact details are correct.");
  const [eligibilityLabel, reviewedEligibility] = toggleGroup("My answers to the must-meet questions are correct.");
  reviewedJob.required = reviewedEvidence.required = true;
  form.append(jobLabel, evidenceLabel);
  if (gates.length) { reviewedEligibility.required = true; form.append(eligibilityLabel); }
  const submit = node("button", "Make a preview", "primary");
  submit.type = "submit";
  submit.disabled = Boolean(requirements.length) || ["unavailable", "release_unverified"].includes(review?.state);
  form.append(submit);
  form.addEventListener("submit", event => {
    event.preventDefault();
    perform(() => request("/api/preview", {
      version: state.version, reviewed_job: reviewedJob.checked,
      reviewed_evidence: reviewedEvidence.checked, reviewed_eligibility: reviewedEligibility.checked,
    }), "", "Preparing the exact preview…").then(saved => {
      if (saved) showFeedback(state.review?.state === "too_long" ? "Shorten the selection or adjust the page limit below."
        : "Preview generated. Inspect the files you chose before approving the export.");
    });
  });
  right.append(form);
}

function loadPostingFile(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".txt") || file.size > 1000000) {
    showFeedback("Choose a UTF-8 text file under 1 MB, or paste the posting directly.", true);
    return;
  }
  file.text().then(text => {
    postingForm.elements.text.value = text;
    showFeedback("Posting loaded. Add the job title and employer, then find keywords.");
  }).catch(() => showFeedback("Could not read that file.", true));
}

for (const control of document.querySelectorAll("[data-page]")) {
  control.addEventListener("click", () => navigate(control.dataset.page));
}
byId("open-review").addEventListener("click", () => navigate("review"));
byId("open-alignment").addEventListener("click", () => {
  navigate("review");
  byId("alignment-box").open = true;
  byId("alignment-summary").focus();
});
styleForm.addEventListener("submit", event => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(styleForm));
  const style = { font: values.font };
  for (const key of ["heading_color", "body_color"]) {
    style[key] = values[key] === defaultStyle[key] ? null : values[key].toUpperCase();
  }
  save(draft => { draft.style = style; }, "Appearance saved. Make a new preview to check the PDF and Word files.");
});
byId("style-default").addEventListener("click", () => {
  save(draft => { draft.style = { font: defaultStyle.font }; }, "Default appearance restored.");
});
function layoutPreset(order) {
  saveLayout(layoutOrder(state.draft).includes("projects") ? [...order, "projects"] : order);
}
byId("experience-first").addEventListener("click", () => layoutPreset(["experience", "education", "licensure"]));
byId("licenses-first").addEventListener("click", () => layoutPreset(defaultSections));
byId("new-application-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const success = await perform(() => request("/api/new-application", {
    version: state.version, keep_selection: form.elements.keep_selection.checked,
  }), state.practice ? "The practice application is ready again." : "New application started. Your history is ready to reuse.");
  if (!success) return;
  form.reset();
  byId("new-application-box").open = false;
  activeTerm = termForNewFact = undefined;
  byId("keyword-filter").value = "";
  fillPostingForm();
  if (!state.practice) postingForm.elements.title.focus();
});
postingForm.addEventListener("submit", event => {
  event.preventDefault();
  const posting = Object.fromEntries(new FormData(postingForm));
  if (posting.text.trim().length < 100) { showFeedback("Paste more of the original posting.", true); return; }
  activeTerm = undefined;
  byId("keyword-filter").value = "";
  save(draft => { draft.posting = posting; }, "Posting saved. Match its requirements to your résumé bullets.")
    .then(saved => { if (saved) { byId("posting-box").open = false; termForNewFact = undefined; } });
});
byId("sample-posting").addEventListener("click", () => {
  postingForm.elements.title.value = "Operations Coordinator";
  postingForm.elements.employer.value = "Northfield Co-op";
  postingForm.elements.text.value = samplePosting;
  postingForm.elements.text.focus();
});
byId("job-file").addEventListener("change", event => loadPostingFile(event.target.files[0]));
const dropzone = document.querySelector(".dropzone");
dropzone.addEventListener("dragover", event => { event.preventDefault(); dropzone.classList.add("is-dragging"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("is-dragging"));
dropzone.addEventListener("drop", event => {
  dropzone.classList.remove("is-dragging");
  if (event.dataTransfer.files.length) { event.preventDefault(); loadPostingFile(event.dataTransfer.files[0]); }
});
byId("copy-terms").addEventListener("click", async () => {
  try {
    const phrases = state.job.terms.filter(item => state.draft.links[item.id]).map(item => item.quote);
    await navigator.clipboard.writeText(phrases.join("\n"));
    showFeedback("Linked terms copied.");
  } catch {
    showFeedback("Clipboard access is unavailable. Select and copy the terms from the keyword bank.", true);
  }
});
byId("keyword-filter").addEventListener("input", renderJob);
byId("manual-term-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const id = crypto.randomUUID();
  const term = { ...Object.fromEntries(new FormData(form)), id };
  activeTerm = id;
  save(draft => { draft.manual_terms.push(term); }, "Passage added to the keyword bank.").then(saved => { if (saved) form.reset(); });
});
identityForm.addEventListener("submit", event => {
  event.preventDefault();
  save(draft => {
    draft.name = identityForm.elements.name.value.trim();
    draft.contacts = identityForm.elements.contacts.value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    if (state.practice !== undefined) draft.portfolio = identityForm.elements.portfolio.value.trim() || null;
  }, "Contact details saved.");
});
async function readJSONFile(event, field, message) {
  const file = event.target.files[0];
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".json") || file.size > 3500000) {
    showFeedback("Choose a JSON file under 3.5 MB.", true);
    return;
  }
  try {
    field.value = await file.text();
    showFeedback(message);
  } catch {
    showFeedback("Could not read that JSON file.", true);
  }
}
byId("history-file").addEventListener("change", event => readJSONFile(event, historyImportForm.elements.profile,
  "JSON loaded. Select Import history to add it to this workspace."));
byId("proposal-file").addEventListener("change", event => readJSONFile(event, proposalForm.elements.proposal,
  "JSON loaded. Select Review suggestions to inspect the proposed changes."));
function closeProposalReview() {
  reviewedProposal = undefined;
  byId("proposal-review").hidden = true;
}
proposalForm.elements.proposal.addEventListener("input", closeProposalReview);
byId("proposal-file").addEventListener("change", closeProposalReview);
proposalForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  closeProposalReview();
  let proposal;
  try {
    proposal = JSON.parse(proposalForm.elements.proposal.value.replace(/^\uFEFF/, ""));
    busy = true;
    const report = await request("/api/proposal/check", { version: state.version, proposal });
    reviewedProposal = { proposal, version: state.version, proposal_version: report.version };
    const list = byId("proposal-list");
    list.replaceChildren();
    for (const [index, row] of report.rows.entries()) {
      const entry = node("section", undefined, "fact-row");
      entry.append(node("h3", row.title), node("p", row.details));
      if (row.quote_origin === "assistant") {
        entry.append(node("p", "Supplied by the assistant. Check your original notes.", "notice warning"),
                     node("p", row.source_label, "caption"));
      } else {
        entry.append(node("p", row.quote_origin === "posting" ? "Quoted from the job posting"
          : "Could not confirm one exact match in the job posting.", "caption"));
      }
      entry.append(node("blockquote", row.source_quote));
      if (row.adds_gate) {
        entry.append(node("p", "Adds a must-meet question for you to answer in Review & export.", "notice warning"));
      }
      if (row.error) entry.append(node("p", row.error, "notice warning"));
      else {
        const [wrapper, input] = toggleGroup("Add suggestion " + (index + 1));
        input.name = "rows";
        input.value = String(index);
        entry.append(wrapper);
      }
      list.append(entry);
    }
    byId("proposal-review").hidden = false;
    showFeedback("Check the source for each suggestion you want to add.");
  } catch (error) {
    showFeedback(error instanceof SyntaxError ? "The suggestions file is not valid JSON." : error.message, true);
  } finally {
    busy = false;
  }
});
byId("proposal-review").addEventListener("submit", async event => {
  event.preventDefault();
  if (!reviewedProposal) return;
  const rows = new FormData(event.currentTarget).getAll("rows").map(Number);
  if (!rows.length) { showFeedback("Check at least one suggestion to add.", true); return; }
  if (await perform(() => request("/api/proposal/accept", { ...reviewedProposal, rows }),
    "Suggestions added to the draft. Review them before making your preview.")) {
    closeProposalReview();
    proposalForm.reset();
  }
});
historyImportForm.addEventListener("submit", async event => {
  event.preventDefault();
  let profile;
  try {
    profile = JSON.parse(historyImportForm.elements.profile.value.replace(/^\uFEFF/, ""));
  } catch {
    showFeedback("The file is not valid JSON. Check it against the template and try again.", true);
    return;
  }
  const saved = await perform(() => request("/api/history/import", { version: state.version, profile }),
                              "History imported. Review the facts before selecting them for a résumé.");
  if (!saved) return;
  historyImportForm.reset();
  byId("history-import-box").open = false;
  fillIdentityForm();
  if (!activeRole) {
    activeRole = sortedRoles(state.draft.roles)[0]?.id;
    if (!activeRole && state.draft.projects?.length) {
      activeRole = state.draft.projects[0].id;
      editingProject = true;
    }
    fillRoleForm();
    fillFactForm();
  }
  renderHistory();
});
for (const [id, project] of [["new-role", false], ["new-project", true]]) {
  byId(id).addEventListener("click", () => {
    editingProject = project;
    activeRole = activeFact = undefined;
    fillRoleForm();
    fillFactForm();
    renderHistory();
    roleForm.elements.title.focus();
  });
}
roleForm.elements.current.addEventListener("change", reflectCurrent);
roleForm.addEventListener("submit", event => {
  event.preventDefault();
  const id = activeRole || crypto.randomUUID();
  const data = Object.fromEntries(new FormData(roleForm));
  const title = data.title.trim();
  const values = editingProject ? { id, title, kind: data.kind, url: data.url.trim() || null } :
    { id, title, organization: data.organization.trim(), start: data.start.trim(),
      end: roleForm.elements.current.checked ? null : data.end.trim() };
  const collection = editingProject ? "projects" : "roles";
  const item = editingProject ? "Project" : "Role";
  const adding = !activeRole;
  save(draft => {
    draft[collection] ||= [];
    const old = draft[collection].findIndex(role => role.id === id);
    if (old === -1) draft[collection].push(values);
    else {
      const prior = draft[collection][old];
      draft[collection][old] = values;
      if (JSON.stringify(prior) !== JSON.stringify(values)) {
        const changed = new Set(draft.facts.filter(fact => fact.role_id === id).map(fact => fact.id));
        for (const [key, answer] of Object.entries(draft.gates)) if (changed.has(answer.reference)) delete draft.gates[key];
      }
    }
  }, item + (adding ? " saved. Add a bullet to use it in your résumé." : " saved.")).then(saved => {
    if (!saved) return;
    activeRole = id;
    fillRoleForm();
    if (adding) { activeFact = undefined; fillFactForm(); }
    renderHistory();
    if (adding) factForm.elements.action.focus();
  });
});
byId("remove-role").addEventListener("click", () => {
  const title = editingProject ? "project" : "role";
  const collection = editingProject ? "projects" : "roles";
  if (!activeRole || !confirm("Remove this " + title + " and all of its résumé bullets?")) return;
  const id = activeRole;
  save(draft => {
    const removed = new Set(draft.facts.filter(item => item.role_id === id).map(item => item.id));
    draft[collection] = draft[collection].filter(item => item.id !== id);
    draft.facts = draft.facts.filter(item => !removed.has(item.id));
    pruneFacts(draft, removed);
  }, editingProject ? "Project removed." : "Role removed.").then(saved => {
    if (!saved) return;
    activeRole = activeFact = undefined;
    fillRoleForm();
    fillFactForm();
    renderHistory();
  });
});
byId("new-fact").addEventListener("click", () => { activeFact = undefined; fillFactForm(); renderHistory(); factForm.elements.action.focus(); });
factForm.addEventListener("submit", event => {
  event.preventDefault();
  if (!activeRole) return;
  const fact = { ...Object.fromEntries(new FormData(factForm)), id: activeFact || crypto.randomUUID(), role_id: activeRole };
  const term = termForNewFact;
  save(draft => {
    const old = draft.facts.findIndex(item => item.id === fact.id);
    if (old === -1) draft.facts.push(fact);
    else {
      const linked = new Set([fact.id]);
      const previouslySelected = draft.selected.includes(fact.id);
      if (["action", "tool", "result"].some(field => draft.facts[old][field] !== fact[field])) pruneFacts(draft, linked);
      if (previouslySelected && !draft.selected.includes(fact.id)) draft.selected.push(fact.id);
      draft.facts[old] = fact;
    }
    if (term) {
      draft.links[term] = fact.id;
      if (!draft.selected.includes(fact.id)) draft.selected.push(fact.id);
    }
  }, term ? "Bullet saved and linked." : "Bullet saved.").then(saved => {
    if (!saved) return;
    termForNewFact = activeFact = undefined;
    fillFactForm();
    if (term) { activeTerm = term; navigate("job"); showFeedback("Bullet linked and added to your draft."); }
    else renderHistory();
  });
});
byId("remove-fact").addEventListener("click", () => {
  if (!activeFact || !confirm("Remove this evidence bullet?")) return;
  const id = activeFact;
  save(draft => { draft.facts = draft.facts.filter(item => item.id !== id); pruneFacts(draft, new Set([id])); },
       "Evidence removed.").then(saved => { if (saved) { activeFact = undefined; fillFactForm(); renderHistory(); } });
});
credentialForm.addEventListener("submit", event => {
  event.preventDefault();
  const item = { ...Object.fromEntries(new FormData(credentialForm)), id: activeCredential || crypto.randomUUID() };
  save(draft => {
    const index = draft.credentials.findIndex(record => record.id === item.id);
    if (index < 0) draft.credentials.push(item);
    else {
      draft.credentials[index] = item;
      for (const [key, answer] of Object.entries(draft.gates)) if (answer.reference === item.id) delete draft.gates[key];
    }
  }, "Credential saved.").then(saved => { if (saved) resetCredential(); });
});
byId("page-limit").addEventListener("change", event => {
  const value = Number(event.target.value);
  save(draft => { draft.page_limit = value; }, "Page limit saved.");
});
byId("export-mode").addEventListener("change", event => {
  const value = event.target.value;
  save(draft => { draft.export_mode = value; }, "File format saved. Make a preview for this format.");
});
byId("recent-releases-box").addEventListener("toggle", event => {
  if (event.target.open && state && !state.practice) loadRecentReleases();
});

function fillPostingForm() {
  for (const [field, value] of Object.entries(state.draft.posting)) postingForm.elements[field].value = value;
  byId("posting-box").open = !state.draft.posting.text;
}

request("/api/state").then(response => {
  state = response;
  fillPostingForm();
  fillIdentityForm();
  activeRole = sortedRoles(state.draft.roles)[0]?.id;
  fillRoleForm();
  renderPage();
}).catch(error => showFeedback(error.message, true));
