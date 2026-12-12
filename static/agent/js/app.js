(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const date = value => value ? new Date(value).toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}) : "";
  const duration = ms => ms < 1000 ? `${ms || 0} ms` : `${(ms / 1000).toFixed(1)} s`;
  const csrf = () => document.cookie.split("; ").find(row => row.startsWith("csrftoken="))?.split("=")[1] || window.AGENT_CSRF;
  async function api(url, options = {}) {
    const response = await fetch(url, {credentials:"same-origin", ...options, headers:{"Content-Type":"application/json","X-CSRFToken":csrf(), ...(options.headers || {})}});
    if (response.status === 204) return null;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || data.detail || Object.values(data).flat().join(" ") || `Request failed (${response.status})`);
    return data;
  }
  function toast(message, error = false) {
    const node = $("#toast"); if (!node) return;
    node.textContent = message; node.className = `toast visible${error ? " error" : ""}`;
    clearTimeout(window.__toastTimer); window.__toastTimer = setTimeout(() => node.classList.remove("visible"), 3000);
  }
  function statusClass(status) { return ["completed","failed","running"].includes(status) ? status : ""; }
  function planTrace(task, target) {
    const steps = task.steps || [];
    if (!steps.length) { target.innerHTML = '<div class="trace-placeholder"><span>↳</span><strong>No trace details</strong></div>'; return; }
    target.innerHTML = `<div class="timeline">${steps.map(step => {
      const kindClass = step.kind === "tool_error" || step.kind === "error" ? "error" : step.kind === "tool" ? "tool" : step.kind === "final" ? "final" : "";
      const details = step.arguments && Object.keys(step.arguments).length || step.result && Object.keys(step.result).length
        ? `<details><summary>Inspect inputs & outputs</summary><pre>${esc(JSON.stringify({arguments:step.arguments,result:step.result,error:step.error,retry_attempt:step.retry_attempt,duration_ms:step.duration_ms},null,2))}</pre></details>` : "";
      return `<article class="timeline-event"><i class="timeline-pin ${kindClass}"></i><h3>${esc(step.kind.replaceAll("_"," "))}${step.tool_name ? ` · ${esc(step.tool_name)}` : ""}</h3><p>${esc(step.summary || step.error || "")}</p>${step.error ? `<p class="error-text">${esc(step.error)}</p>` : ""}${details}</article>`;
    }).join("")}</div>`;
  }
  async function loadDashboard() {
    try {
      const data = await api("/api/dashboard/");
      $("#statTotal").textContent = data.total; $("#statCompleted").textContent = data.completed;
      $("#statFailed").textContent = data.failed; $("#statRunning").textContent = data.running;
      $("#statRate").textContent = data.success_rate; $("#successBar").style.width = `${data.success_rate}%`;
      $("#avgDuration").textContent = duration(data.average_duration_ms);
      $("#recentTasks").innerHTML = data.recent.length ? data.recent.map(task => `<a class="activity-row" href="/traces/?task=${task.id}"><i class="activity-status ${statusClass(task.status)}"></i><span class="activity-main"><strong>${esc(task.goal)}</strong><small>${date(task.created_at)} · ${esc(task.status)}</small></span><span class="activity-duration">${duration(task.duration_ms)}</span></a>`).join("") : '<div class="empty-state">No tasks yet. Start a conversation to see activity.</div>';
      const config = await api("/api/configuration/");
      $("#providerLabel").textContent = config.provider === "mock" ? "Mock provider" : "OpenRouter";
      $("#providerStatus").textContent = config.provider === "mock" ? "Local mock mode" : "Ready to work";
      $("#providerDescription").textContent = config.provider === "mock" ? "Use the mock provider or configure OpenRouter in .env." : "Your agent is available for a new task.";
    } catch (error) { toast(error.message, true); }
  }
  async function loadWorkspace() {
    try {
      const [tools, config] = await Promise.all([api("/api/tools/"), api("/api/configuration/")]);
      $("#toolCount").textContent = `${tools.length} tools`;
      $("#toolList").innerHTML = tools.map(tool => `<div class="tool-row"><span class="tool-glyph">${tool.name === "calculator" ? "∑" : tool.name === "web_search" ? "⌕" : tool.name === "memory_search" ? "▤" : tool.name === "file_reader" ? "▧" : tool.name === "database" ? "◫" : "☷"}</span><div class="tool-info"><strong>${esc(tool.name.replaceAll("_"," "))}</strong><p>${esc(tool.description)}</p></div><span class="permission-tag">${esc(tool.permission)}</span></div>`).join("");
      $("#workspaceConfig").innerHTML = `<div class="config-value"><small>Model</small><strong>${esc(config.model)}</strong></div><div class="config-value"><small>Provider</small><strong>${esc(config.provider)}</strong></div><div class="config-value"><small>Maximum iterations</small><strong>${config.max_iterations}</strong></div>`;
    } catch (error) { toast(error.message, true); }
  }
  async function loadMemories(query = "") {
    try {
      const [items, conversations] = await Promise.all([
        api(`/api/memories/${query ? `?q=${encodeURIComponent(query)}` : ""}`),
        api("/api/conversations/")
      ]);
      $("#memoryCount").textContent = `${items.length} record${items.length === 1 ? "" : "s"} · your private memory`;
      $("#memoryList").innerHTML = items.length ? items.map(item => `<div class="memory-row"><span class="memory-type">${esc(item.kind)}</span><div class="memory-content">${esc(item.content)}</div><span class="memory-date">${date(item.created_at)}</span><button class="delete-memory" title="Delete memory" data-memory-id="${item.id}">×</button></div>`).join("") : '<div class="empty-state">No matching memories. Completed tasks are recorded as episodes.</div>';
      $("#conversationList").innerHTML = conversations.length ? conversations.map(conversation => `<details class="conversation-card"><summary><strong>${esc(conversation.title)}</strong><small>${date(conversation.updated_at)} · ${conversation.messages.length} messages</small></summary><div class="conversation-messages">${conversation.messages.map(message => `<div class="conversation-message"><strong>${esc(message.role)}</strong><p>${esc(message.content)}</p></div>`).join("") || '<div class="empty-state">No messages in this conversation.</div>'}</div></details>`).join("") : '<div class="empty-state">No saved conversations yet.</div>';
      $("#memoryList").onclick = async event => {
        const button = event.target.closest("[data-memory-id]"); if (!button || !confirm("Delete this memory record?")) return;
        try { await api(`/api/memories/${button.dataset.memoryId}/`, {method:"DELETE"}); await loadMemories($("#memoryQuery")?.value || ""); toast("Memory deleted."); } catch (error) { toast(error.message,true); }
      };
    } catch (error) { toast(error.message, true); }
  }
  async function loadTraces() {
    try {
      const tasks = await api("/api/tasks/");
      $("#traceTaskList").innerHTML = tasks.length ? tasks.map(task => `<div class="trace-task" data-task-id="${task.id}"><strong>${esc(task.goal)}</strong><small>${esc(task.status)} · ${date(task.created_at)} · ${duration(task.duration_ms)}</small></div>`).join("") : '<div class="empty-state">No executions recorded yet.</div>';
      $("#traceTaskList").onclick = event => { const row = event.target.closest("[data-task-id]"); if (row) showTrace(row.dataset.taskId); };
      $("#refreshTraces").onclick = loadTraces;
      const wanted = new URLSearchParams(location.search).get("task");
      if (wanted && tasks.some(task => String(task.id) === wanted)) showTrace(wanted);
      else if (tasks.length) showTrace(tasks[0].id);
    } catch (error) { toast(error.message, true); }
  }
  async function showTrace(id) {
    try {
      document.querySelectorAll(".trace-task").forEach(row => row.classList.toggle("selected", row.dataset.taskId === String(id)));
      const task = await api(`/api/tasks/${id}/`);
      $("#traceDetail").innerHTML = `<div class="trace-detail-title"><h2>${esc(task.goal)}</h2><p><span class="eval-status ${task.status === "completed" ? "pass" : "fail"}">${esc(task.status)}</span> · ${date(task.created_at)} · ${duration(task.duration_ms)} · ${task.steps.length} events</p></div><div id="traceTimeline"></div>${task.final_output ? `<div class="trace-final"><h3>Final output</h3><p>${esc(task.final_output)}</p></div>` : ""}${task.diagnostic?.recommendation ? `<div class="recommendation"><strong>Diagnostic · ${esc(task.diagnostic.lever)}</strong><p>${esc(task.diagnostic.recommendation)}</p></div>` : ""}`;
      planTrace(task, $("#traceTimeline"));
    } catch (error) { toast(error.message, true); }
  }
  async function loadDiagnostics() {
    try {
      const rows = await api("/api/diagnostics/");
      $("#diagnosticList").innerHTML = rows.length ? rows.map(row => `<article class="diagnostic-row"><div class="diagnostic-meta"><span>Task #${row.task_id} · ${esc(row.diagnostic.lever)}</span><span>${date(row.created_at)}</span></div><h3>${esc(row.goal)}</h3><p>${esc(row.diagnostic.issue)}</p><p class="recommendation"><strong>Suggested improvement:</strong> ${esc(row.diagnostic.recommendation)}</p>${row.diagnostic.errors?.length ? `<p>Errors: ${esc(row.diagnostic.errors.join(" · "))}</p>` : ""}</article>`).join("") : '<div class="empty-state">No failed tasks yet. Diagnostics will appear here when an execution needs attention.</div>';
    } catch (error) { toast(error.message, true); }
  }
  async function loadSettings() {
    try {
      const data = await api("/api/configuration/");
      $("#settingModel").value = data.model; $("#settingIterations").value = data.max_iterations; $("#settingRetries").value = data.max_retries;
      $("#apiKeyState").textContent = data.provider === "mock" ? "Mock provider active · API key not required" : data.api_key_configured ? "OpenRouter key configured on server" : "OpenRouter API key not configured";
      $("#settingTools").innerHTML = data.available_tools.map(tool => `<label class="tool-toggle"><input type="checkbox" value="${esc(tool.name)}" ${data.enabled_tools.includes(tool.name) ? "checked" : ""}>${esc(tool.name.replaceAll("_"," "))}</label>`).join("");
      $("#settingsForm").onsubmit = async event => {
        event.preventDefault();
        const payload = {model:$("#settingModel").value, max_iterations:Number($("#settingIterations").value), max_retries:Number($("#settingRetries").value), enabled_tools:[...$("#settingTools").querySelectorAll("input:checked")].map(input=>input.value)};
        try { await api("/api/configuration/", {method:"PATCH",body:JSON.stringify(payload)}); $("#settingsMessage").textContent="Settings saved."; toast("Agent settings saved."); }
        catch (error) { $("#settingsMessage").textContent=error.message; toast(error.message,true); }
      };
    } catch (error) { toast(error.message, true); }
  }
  async function loadEvaluations() {
    try {
      const data = await api("/api/evaluations/");
      $("#evalTotal").textContent=data.summary.total; $("#evalPassed").textContent=data.summary.passed;
      $("#evalRate").textContent=data.summary.completion_rate; $("#evalBar").style.width=`${data.summary.completion_rate}%`;
      $("#toolRate").textContent=data.summary.tool_success_rate;
      $("#failureRate").textContent=data.summary.failure_rate;
      $("#memoryAccuracy").textContent=data.summary.memory_retrieval_accuracy;
      $("#averageSteps").textContent=data.summary.average_steps;
      $("#evaluationDuration").textContent=duration(data.summary.average_duration_ms);
      $("#evaluationList").innerHTML = data.items.length ? data.items.map(item => `<div class="evaluation-row"><strong>${esc(item.name)}</strong><span class="eval-category">${esc(item.category)}</span><span class="eval-status ${item.passed?"pass":"fail"}">${item.passed?"Passed":"Failed"}</span><span class="eval-metric">${item.metrics.steps || 0} steps · ${duration(item.metrics.duration_ms || 0)}</span></div>`).join("") : '<div class="empty-state">No evaluation results yet. Run the suite to establish a baseline.</div>';
      $("#runEvaluations").onclick=async event=>{const button=event.currentTarget;button.disabled=true;button.textContent="Running suite…";try{const result=await api("/api/evaluations/run/",{method:"POST",body:"{}"});toast(`Evaluation suite finished: ${result.results.filter(r=>r.passed).length}/${result.results.length} passed.`);await loadEvaluations();}catch(error){toast(error.message,true);}finally{button.disabled=false;button.textContent="▶ Run evaluation suite";}};
    } catch (error) { toast(error.message,true); }
  }
  function initChat() {
    const messages = $("#chatMessages"), input = $("#chatInput"), form = $("#chatForm"), send = $("#sendButton");
    let conversationId = null;
    const addBubble = (role, text, meta = "") => {
      $(".welcome-message", messages)?.remove();
      const bubble = document.createElement("div"); bubble.className=`chat-bubble ${role}`;
      bubble.textContent=text;
      if (meta) { const small=document.createElement("small");small.textContent=meta;bubble.appendChild(small); }
      messages.appendChild(bubble);messages.scrollTop=messages.scrollHeight;
    };
    const addLive = (title, body, kind = "") => {
      const wrap=$("#liveTrace");
      if ($(".trace-placeholder",wrap)) wrap.innerHTML="";
      const item=document.createElement("article");item.className="timeline-event";
      item.innerHTML=`<i class="timeline-pin ${kind}"></i><h3>${esc(title)}</h3><p>${esc(body)}</p>`;
      wrap.appendChild(item);wrap.scrollTop=wrap.scrollHeight;
    };
    $("#newChat").onclick=()=>{conversationId=null;messages.innerHTML='<div class="welcome-message"><div class="welcome-orb">✳</div><h2>What would you like to accomplish?</h2><p>I can reason through tasks and use my approved tools along the way.</p></div>';$("#liveTrace").innerHTML='<div class="trace-placeholder"><span>↳</span><strong>Trace appears here</strong><small>Submit a goal to see the plan and tool activity.</small></div>';$("#traceStatus").textContent="IDLE";};
    document.querySelectorAll("[data-prompt]").forEach(button=>button.onclick=()=>{input.value=button.dataset.prompt;input.focus();});
    form.onsubmit=async event=>{
      event.preventDefault();const goal=input.value.trim();if(!goal)return;
      input.value="";input.disabled=true;send.disabled=true;send.textContent="Working…";$("#traceStatus").textContent="RUNNING";$("#traceStatus").classList.add("active");
      addBubble("user",goal);addLive("Task received",goal,"");
      try{
        const data=await api("/api/chat/",{method:"POST",body:JSON.stringify({message:goal,conversation_id:conversationId})});
        conversationId=data.conversation_id;const task=data.task;
        $("#iterationSetting").textContent=`${task.steps.length} trace events`;
        task.steps.forEach(step=>{const title=step.tool_name?`${step.kind.replaceAll("_"," ")} · ${step.tool_name}`:step.kind.replaceAll("_"," ");const body=step.summary||step.error||JSON.stringify(step.result||{});addLive(title,body,step.kind==="tool_error"||step.kind==="error"?"error":step.kind==="tool"?"tool":step.kind==="final"?"final":"");});
        addBubble("assistant",task.final_output,`${task.status} · ${duration(task.duration_ms)}`);
        if(task.diagnostic?.recommendation)addLive(`Diagnostic · ${task.diagnostic.lever}`,task.diagnostic.recommendation,"error");
        $("#traceStatus").textContent=task.status.toUpperCase();$("#traceStatus").classList.remove("active");
      }catch(error){addBubble("assistant",`Task could not be completed: ${error.message}`);addLive("Request failed",error.message,"error");$("#traceStatus").textContent="FAILED";$("#traceStatus").classList.remove("active");}
      finally{input.disabled=false;send.disabled=false;send.innerHTML='Run task <span>↑</span>';input.focus();}
    };
    input.addEventListener("keydown",event=>{if(event.key==="Enter"&&!event.shiftKey){event.preventDefault();form.requestSubmit();}});
    api("/api/configuration/").then(data=>{$("#iterationSetting").textContent=`${data.max_iterations} max steps`;$("#providerLabel").textContent=data.provider==="mock"?"Mock provider":"OpenRouter";}).catch(()=>{});
  }
  document.addEventListener("DOMContentLoaded",()=>{
    const theme=localStorage.getItem("agentos-theme");if(theme)document.documentElement.dataset.theme=theme;
    $("#themeToggle")?.addEventListener("click",()=>{const next=document.documentElement.dataset.theme==="dark"?"light":"dark";document.documentElement.dataset.theme=next;localStorage.setItem("agentos-theme",next);});
    $(".mobile-menu")?.addEventListener("click",()=>$(".sidebar").classList.toggle("open"));
  });
  window.AgentOS={api,toast,loadDashboard,loadWorkspace,loadMemories,loadTraces,loadDiagnostics,loadSettings,loadEvaluations,initChat};
})();
