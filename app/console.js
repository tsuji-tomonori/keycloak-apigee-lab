"use strict";
const $ = (id) => document.getElementById(id);
const pretty = (value) => JSON.stringify(value, null, 2);
const node = (name, text) => {
  const n = document.createElement(name);
  if (text != null) n.textContent = text;
  return n;
};
let data,
  page,
  submit,
  busy = false;
const definitions = {
  clients: [
    "Applications",
    "ログインに使うアプリを登録します。名前を選ぶと Client Metadata を編集できます。",
    "Application",
    ["Name", "Type", "Client ID", "System code", "Tier"],
    () =>
      data.clients.map((c) => [
        c.name,
        c.app_type,
        c.client_id,
        c.client_metadata.system_code,
        c.client_metadata.tier,
      ]),
  ],
  users: [
    "Users",
    "ユーザー名を選ぶと、アプリ側の属性と本人設定を編集できます。",
    null,
    ["Name", "Email", "部署", "役職", "User ID"],
    () =>
      data.users.map((u) => {
        const p = person(u);
        return [u.name, u.email, p.department, p.job_title, u.user_id];
      }),
  ],
  saml: [
    "SAML 属性",
    "config/saml.json に設定した SAML 属性名と、config/people.json の値です。値を変更したら web と backend を再起動します。",
    null,
    ["JWT 名", "SAML Attribute Name"],
    () => Object.entries(data.saml).map(([key, wire]) => [key, wire, ...data.people.map((p) => p[key])]),
  ],
  proxies: [
    "API proxies",
    "同梱の社員 API テンプレートから Proxy を作成し、test 環境にデプロイします。",
    "API Proxy",
    ["Name", "Base path", "Revision", "Environment"],
    () => data.proxies.map((p) => [p.name, p.base, p.revision, p.base ? "test" : "未デプロイ"]),
  ],
  products: [
    "API products",
    "API Proxy と許可するリソースの組み合わせを登録します。",
    "API Product",
    ["Name", "Proxies", "Resources", "Approval"],
    () => data.products.map((p) => [p.name, p.proxies.join(", "), p.apiResources.join(", "), p.approvalType]),
  ],
  developers: [
    "Developers",
    "Developer App の所有者を登録します。社員ログインのユーザーとは別に管理されます。",
    "Developer",
    ["User name", "Email", "First name", "Last name"],
    () => data.developers.map((d) => [d.userName, d.email, d.firstName, d.lastName]),
  ],
  apps: [
    "Apps",
    "Developer App と API Product を関連付けます。JWT の azp と App の auth0_client_id が一致した場合にアクセスできます。",
    "App",
    ["Name", "Developer", "API products", "auth0_client_id"],
    () => data.apps.map((a) => [a.name, a.developer, a.products.join(", "), a.client_id]),
  ],
  test: [
    "JWT・API テスト",
    "選択したアプリでトークンを取得すると、署名検証後のクレームと API の応答を比較できます。",
  ],
};
const errors = {
  already_exists: "同じ名前が登録されています。別の名前を入力してください。",
  base_path_conflict: "このベースパスは既に使用されています。",
  invalid_input: "入力形式を確認してください。",
  invalid_client_metadata: "メタデータはキーと値が文字列の JSON オブジェクトで、最大 10 項目です。",
  login_required: "トークンの期限が切れました。再度ログインしてください。",
  action_failed_or_denied: "Action が処理を拒否したか、実行に失敗しました。",
  lab_not_ready: "初期登録中です。接続を再試行しています…",
  not_ready: "初期登録中です。接続を再試行しています…",
  invalid_developer: "メールアドレスと氏名を確認してください。",
};
const person = (u) => data.people.find((p) => "samlp|entra|" + p.username === u.user_id);
function notify(message = "", bad = false) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
  $("notice").classList.toggle("bad", bad);
}
async function post(path, body = {}) {
  const r = await fetch("/console/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lab": "1" },
    body: JSON.stringify(body),
  });
  const result = await r.json().catch(() => ({}));
  if (!r.ok) {
    let code = typeof result.detail === "string" ? result.detail : "invalid_input";
    throw Object.assign(
      new Error(errors[code] || "処理に失敗しました。" + code + " (HTTP " + r.status + ")"),
      { code },
    );
  }
  return result;
}
function options(select, list, preferred) {
  select.replaceChildren(...list.map(([value, label]) => new Option(label || value, value)));
  if (list.some(([v]) => v === preferred)) select.value = preferred;
}
function draw() {
  if (!data) return;
  const key = location.hash.slice(1);
  page = Object.hasOwn(definitions, key) ? key : "clients";
  const [title, desc, add] = definitions[page];
  document.title = title + " | 認可の実験室";
  const isApi = ["proxies", "products", "developers", "apps"].includes(page);
  document.body.classList.toggle("apigee", isApi);
  $("crumb").textContent = isApi
    ? "Apigee　/　lab"
    : page === "test"
      ? "動作確認"
      : "Auth0　/　localhost:4443";
  for (const a of document.querySelectorAll("nav a")) {
    const current = a.hash === "#" + page;
    a.classList.toggle("active", current);
    if (current) {
      a.setAttribute("aria-current", "page");
      a.scrollIntoView({ inline: "nearest", block: "nearest" });
    } else a.removeAttribute("aria-current");
  }
  $("title").textContent = title;
  $("description").textContent = desc;
  $("add").hidden = !add;
  $("add").textContent = "＋ " + add + " を作成";
  $("content").hidden = false;
  $("test").hidden = page !== "test";
  $("collection").hidden = page === "test";
  $("hint").hidden = page !== "clients";
  if (page === "test") tests();
  else renderRows();
}
function renderRows() {
  let labels = definitions[page][3];
  if (page === "saml") labels = labels.concat(data.people.map((p) => p.username));
  const row = node("tr");
  row.append(...labels.map((key) => node("th", key)));
  $("columns").replaceChildren(row);
  $("rows").replaceChildren();
  const filter = $("filter").value.trim().toLowerCase();
  definitions[page][4]().forEach((values, index) => {
    if (!values.join(" ").toLowerCase().includes(filter)) return;
    const tr = node("tr");
    values.forEach((v, i) => {
      const td = node("td", v ?? "—");
      td.dataset.key = labels[i];
      if (i === 0 && ["users", "clients"].includes(page)) {
        const button = node("button", v);
        button.className = "link";
        button.onclick = () => edit(data[page][index]);
        td.replaceChildren(button);
      }
      tr.append(td);
    });
    $("rows").append(tr);
  });
  const count = $("rows").children.length;
  $("count").textContent = count + " 件";
  $("empty").hidden = !!count;
}
async function refresh(message = "") {
  try {
    data = await post("state");
    notify(message);
    draw();
  } catch (e) {
    notify(e.message, true);
    if (["not_ready", "lab_not_ready"].includes(e.code)) setTimeout(() => refresh(), 3000);
    else if (!data) {
      const retry = node("button", "再試行");
      retry.onclick = () => refresh();
      $("notice").append("　", retry);
    }
  }
}
window.addEventListener("hashchange", () => {
  $("filter").value = "";
  notify();
  draw();
});
$("filter").oninput = renderRows;
$("reload").onclick = () => refresh("一覧を更新しました。");
$("add").onclick = () => edit();
$("cancel").onclick = $("close").onclick = () => $("editor").close();
$("editor").oncancel = (e) => {
  if (busy) e.preventDefault();
};
function field(label, id, value = "", list) {
  const box = node("label", label);
  const input = node(list ? "select" : typeof value === "object" ? "textarea" : "input");
  input.id = "f-" + id;
  if (list) options(input, list, value);
  else if (typeof value === "object") {
    input.rows = 5;
    input.value = pretty(value);
  } else {
    input.value = value;
    input.maxLength = 80;
  }
  input.required = list ? list.length === 0 : true;
  box.append(input);
  $("fields").append(box);
  return input;
}
const note = (text) => $("fields").append(node("p", text));
function metadata(input, previous = {}) {
  let parsed;
  try {
    parsed = JSON.parse(input.value);
  } catch {
    throw Error("JSON の構文を確認してください。");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
    throw Error("JSON オブジェクトを入力してください。");
  const removed = Object.keys(previous).filter((k) => !Object.hasOwn(parsed, k));
  return { ...Object.fromEntries(removed.map((k) => [k, null])), ...parsed };
}
function edit(item) {
  const d = $("editor");
  $("editTitle").textContent = item ? item.name : definitions[page][2] + " を作成";
  $("fields").replaceChildren();
  $("error").hidden = true;
  $("save").textContent = item ? "変更を保存" : "作成";
  const products = data.products.map((p) => [p.name]);
  if (page === "clients") {
    if (item) {
      note("Client ID　" + item.client_id);
      note("Callback　" + (item.callbacks.join(", ") || "なし"));
    }
    const name = item ? null : field("Name", "name", "employee-web");
    const meta = field(
      "Client Metadata",
      "meta",
      item?.client_metadata || { system_code: "HR01", tier: "standard" },
    );
    note("値は文字列で入力します。変更は次のトークン発行時に反映されます。");
    const product = item
      ? null
      : field("連携する API Product", "product", "hr-read", [...products, ["", "後で Apps から登録"]]);
    if (!item) note("Product を指定すると demo@example.test の App も作成します。");
    submit = async () => {
      const r = await post(
        item ? "metadata" : "application",
        item
          ? { client_id: item.client_id, metadata: metadata(meta, item.client_metadata) }
          : { name: name.value.trim(), metadata: metadata(meta), product: product.value },
      );
      sessionStorage.setItem("selected-client", item?.client_id || r.client_id);
      return item
        ? "変更を保存しました。再発行すると新しい値が入ります。"
        : "登録しました。JWT・API テストでログインできます。";
    };
  } else if (page === "users") {
    const p = person(item);
    note(p.username + "　" + p.department + "　" + p.job_title);
    const app = field("App Metadata", "app", item.app_metadata);
    const user = field("User Metadata", "user", item.user_metadata);
    note("App Metadata は管理者用、User Metadata は利用者の設定です。");
    submit = () =>
      post("user", {
        username: p.username,
        app_metadata: metadata(app, item.app_metadata),
        user_metadata: metadata(user, item.user_metadata),
      });
  } else {
    const kind = page;
    const name = field(kind === "developers" ? "User name" : "Name", "name");
    name.pattern = "[A-Za-z][A-Za-z0-9_\\-]{0,62}";
    name.title = "英字で始まる半角英数字、ハイフン、アンダースコアの63文字以内";
    const inputs = { name };
    if (kind === "proxies") {
      inputs.base = field("Base path", "base", "/staff");
      note("英字で始まる 1 階層のみ使えます。例　/staff");
      $("save").textContent = "作成してデプロイ";
    } else if (kind === "developers") {
      inputs.email = field("Email", "email");
      inputs.email.type = "email";
      inputs.first = field("First name", "first");
      inputs.last = field("Last name", "last");
    } else if (kind === "products") {
      inputs.proxy = field(
        "API proxy",
        "proxy",
        "employee-api",
        data.proxies.filter((p) => p.base).map((p) => [p.name]),
      );
      inputs.employees = field("API resources", "employees", "false", [
        ["false", "/me"],
        ["true", "/me ＋ /employees/*"],
      ]);
    } else {
      inputs.email = field(
        "Developer",
        "email",
        "demo@example.test",
        data.developers.map((d) => [d.email]),
      );
      inputs.client_id = field(
        "Application",
        "client",
        sessionStorage.getItem("selected-client"),
        data.clients.map((c) => [c.client_id, c.name + " · " + c.client_id]),
      );
      inputs.product = field("API product", "product", "hr-read", products);
    }
    submit = () =>
      post(
        "resources/" + kind,
        Object.fromEntries(
          Object.entries(inputs).map(([k, v]) => [
            k,
            k === "employees" ? v.value === "true" : v.value.trim(),
          ]),
        ),
      );
  }
  d.showModal();
}
$("form").onsubmit = async (e) => {
  e.preventDefault();
  if (busy) return;
  const label = $("save").textContent;
  $("save").textContent = "登録中…";
  $("error").hidden = true;
  busy = $("save").disabled = $("cancel").disabled = $("close").disabled = true;
  try {
    const result = await submit();
    $("editor").close();
    $("filter").value = "";
    await refresh(typeof result === "string" ? result : "保存しました。");
  } catch (err) {
    $("error").textContent = err.message;
    $("error").hidden = false;
  } finally {
    busy = $("save").disabled = $("cancel").disabled = $("close").disabled = false;
    $("save").textContent = label;
  }
};
function tests() {
  const eligible = data.clients.filter((c) => c.callbacks.includes(data.callback));
  options(
    $("client"),
    eligible.map((c) => [c.client_id, c.name + " · " + c.client_id]),
    sessionStorage.getItem("selected-client") || data.tokens?.access.azp,
  );
  $("login").disabled = $("machine").disabled = !eligible.length;
  $("clear").disabled = !data.tokens;
  $("clientInfo").textContent = eligible.length
    ? "この画面で作成したアプリ、または同じコールバックを持つアプリを選べます。"
    : "先に Applications から Application を作成してください。";
  $("identity").textContent = data.tokens
    ? data.tokens.access.sub +
      "　／　" +
      new Date(data.tokens.access.exp * 1000).toLocaleTimeString("ja-JP") +
      " まで有効"
    : "トークン未取得";
  $("idtoken").disabled = !data.tokens?.id;
  showClaims("access");
  options($("path"), [
    ["/me", "本人の属性　/me"],
    ...data.people.map((p) => [
      "/employees/" + p.employee_id,
      p.employee_id + "　" + p.name + "　" + p.department,
    ]),
  ]);
  options(
    $("app"),
    data.apps.map((a) => [a.name, a.name + " · " + a.products.join(", ")]),
    data.apps.find((a) => a.client_id === $("client").value)?.name,
  );
  matchApp();
}
function matchApp() {
  const matched = data.apps.find((a) => a.client_id === $("client").value);
  if (matched) $("app").value = matched.name;
  $("send").disabled = !data.tokens || data.tokens.access.azp !== $("client").value || !data.apps.length;
  if (data.tokens && data.tokens.access.azp !== $("client").value)
    $("identity").textContent = "別のアプリで発行された JWT です。選択したアプリで再取得してください。";
  else if (data.tokens)
    $("identity").textContent =
      data.tokens.access.sub +
      "　／　" +
      new Date(data.tokens.access.exp * 1000).toLocaleTimeString("ja-JP") +
      " まで有効";
  if (!matched && $("client").value)
    $("clientInfo").textContent =
      "選択中の Application に対応する App がありません。Apps から追加してください。";
  else if ($("client").value)
    $("clientInfo").textContent = "ログインすると、選択したアプリのメタデータを使って JWT が発行されます。";
  matchProxy();
}
function matchProxy() {
  const app = data.apps.find((a) => a.name === $("app").value);
  const proxy = data.products.find((p) => app?.products.includes(p.name))?.proxies[0];
  options(
    $("proxy"),
    data.proxies.filter((p) => p.base).map((p) => [p.base, p.name + " · " + p.base]),
    data.proxies.find((p) => p.name === proxy)?.base,
  );
  resetResult();
}
function resetResult() {
  $("body").hidden = true;
  $("status").textContent = "";
  $("endpoint").textContent = "GET " + $("proxy").value + $("path").value;
}
function showClaims(type) {
  $("access").classList.toggle("active", type === "access");
  $("idtoken").classList.toggle("active", type === "id");
  $("claims").textContent = data.tokens
    ? pretty(data.tokens[type])
    : "ログインまたは Client Credentials で取得します。";
}
$("access").onclick = () => showClaims("access");
$("idtoken").onclick = () => showClaims("id");
$("client").onchange = () => {
  sessionStorage.setItem("selected-client", $("client").value);
  matchApp();
};
$("app").onchange = matchProxy;
for (const key of ["path", "proxy", "mode"]) $(key).onchange = resetResult;
for (const key of ["machine", "login", "clear", "send"])
  $(key).onclick = async () => {
    if (busy) return;
    busy = true;
    notify();
    const label = $(key).textContent;
    $(key).textContent = "処理中…";
    $(key).disabled = true;
    try {
      if (key === "send") {
        const app = data.apps.find((a) => a.name === $("app").value);
        const result = await post("call", {
          app: app.name,
          developer: app.developer,
          base: $("proxy").value,
          path: $("path").value,
          mode: $("mode").value,
        });
        $("status").textContent = "HTTP " + result.status;
        $("status").classList.toggle("bad", result.status >= 400);
        $("body").hidden = false;
        $("body").textContent = pretty(result.body);
      } else {
        const r = await post(key, { client_id: $("client").value, scope: $("scope").checked });
        if (key === "login") location.assign(r.location);
        else await refresh();
      }
    } catch (e) {
      notify(e.message, true);
    } finally {
      busy = false;
      $(key).textContent = label;
      if (key === "send" || key === "login" || key === "machine") $(key).disabled = false;
    }
  };
refresh().then(() => {
  if (location.search.includes("error=login")) {
    notify("ログインできませんでした。アプリとユーザーを確認してもう一度お試しください。", true);
    history.replaceState(null, "", "/console#test");
  }
});
