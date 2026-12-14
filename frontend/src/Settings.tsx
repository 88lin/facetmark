import { CapsuleButton } from "./ui/controls";
import { useEffect, useRef, useState } from "react";
import {
  Check,
  Copy,
  ExternalLink,
  FlaskConical,
  LoaderCircle,
  MessageCircle,
  Network,
  RefreshCw,
  Save,
} from "lucide-react";
import { api, ApiError, getToken, post, type Probe, type Setting, type Setup } from "./api";
import { useText, type Language } from "./locale";
import { ModelPicker, type Catalog } from "./ModelPicker";
import { ModelProfiles, type AppliedProfile } from "./ModelProfiles";
import { ReasoningSettings } from "./ReasoningSettings";
import { SummaryPreferences } from "./SummaryPreferences";
import { ProcessingPreferences } from "./ProcessingPreferences";
import "./local-embedding.css";
import "./settings-maintenance.css";

type LocalAgent = { id: string; name: string; installed: boolean; path?: string | null };
type ModelSetting = Setting & { active_value?: unknown };
type LocalEmbeddingRuntime = { supported: boolean; packaged: boolean;
  reason: "available" | "desktop-unavailable" | "dependency-missing" };

export function Models({ active = true, setup, refresh, showHeading = true, onSummarize }: { active?: boolean; setup: Setup | null; refresh: () => Promise<void>; showHeading?: boolean; onSummarize?: () => void }) {
  const t = useText();
  const [agents, setAgents] = useState<LocalAgent[]>([]);
  const [detecting, setDetecting] = useState(true);
  const [detectionError, setDetectionError] = useState("");
  const [rows, setRows] = useState<ModelSetting[]>([]);
  const [localRuntime, setLocalRuntime] = useState<LocalEmbeddingRuntime | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [results, setResults] = useState<Record<string, Probe>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [consent, setConsent] = useState(false);
  const [loadingSettings, setLoadingSettings] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [channelFeedback, setChannelFeedback] = useState<Record<string, { text: string; saved: boolean }>>({});
  const [testingAndSaving, setTestingAndSaving] = useState(false);
  const agentModels = useRef<Record<string, string>>({});
  const agentEfforts = useRef<Record<string, string>>({});
  const [chatCatalog, setChatCatalog] = useState<Catalog | null>(null);
  const [summaryDefaults, setSummaryDefaults] = useState<Partial<Record<Language, string>>>({});
  const [needsReload, setNeedsReload] = useState(false);
  const [profileRevision, setProfileRevision] = useState(0);
  const actionGate = useRef(false);
  const detectionAbort = useRef<AbortController | null>(null);
  const agentEditVersion = useRef(0);
  const preserveDetectionDraft = useRef(false);
  const lastAgent = useRef<{ preference: string; id: string } | null>(null);
  const hasDraft = Object.keys(draft).length > 0;
  const settingsLoaded = useRef(false);
  const settingsRead = useRef(0);
  const connectionField = (key: string, channel: string) =>
    (key.startsWith(`${channel}_`) && key !== "chat_concurrency") || (channel === "embed" && key === "local_embed_path");
  const channelDirty = (channel: string) => Object.keys(draft).some(
    key => connectionField(key, channel));
  const channelPassed = (channel: string) => results[channel]
    ? results[channel].ok && results[channel].dim_matches !== false
    : !channelDirty(channel) && Boolean(setup?.channels[channel]?.tested);
  const channelPayload = (channel: string) => Object.fromEntries(Object.entries(draft).filter(
    ([key]) => connectionField(key, channel)));
  const channelStatus = (channel: string) => {
    if (busy === channel) return t("正在测试…", "Testing…");
    if (results[channel] && (!results[channel].ok || results[channel].dim_matches === false))
      return t("测试未通过", "Test failed");
    const dirty = channelDirty(channel);
    if (dirty)
      return results[channel]?.ok && results[channel]?.dim_matches !== false
        ? t("草稿已测试 · 尚未保存", "Draft tested · not saved")
        : t("尚未保存 · 需测试", "Unsaved · needs test");
    return setup?.channels[channel]?.tested
      ? t("已测试", "Tested")
      : setup?.channels[channel]?.configured
        ? t("待测试", "Needs test")
        : t("未配置", "Not configured");
  };
  async function detect() {
    detectionAbort.current?.abort();
    const request = new AbortController();
    detectionAbort.current = request;
    const editVersion = agentEditVersion.current;
    setDetecting(true);
    setDetectionError("");
    try {
      const found = await api<{ agents: LocalAgent[] }>("/admin/agents", { signal: request.signal });
      if (request.signal.aborted) return [];
      preserveDetectionDraft.current = agentEditVersion.current !== editVersion;
      setAgents(found.agents);
      return found.agents;
    } catch {
      if (request.signal.aborted) return [];
      setAgents([]);
      setDetectionError(t("暂时无法检测本机 Agent，请重新检测。", "Agent detection failed. Please retry."));
      return [];
    } finally {
      if (!request.signal.aborted) setDetecting(false);
    }
  }
  async function load(suggestAgent = false) {
    const sequence = ++settingsRead.current;
    setLoadingSettings(true); setLoadError("");
    try {
      const data = await api<{ settings: ModelSetting[]; channels: { chat: { configured: boolean } };
        summary_prompt_defaults?: Record<Language, string>; local_embedding_runtime?: LocalEmbeddingRuntime }>("/admin/settings");
      if (sequence !== settingsRead.current) return false;
      setRows(data.settings);
      setLocalRuntime(data.local_embedding_runtime || null);
      setSummaryDefaults(data.summary_prompt_defaults || {});
      if (suggestAgent) {
        const found = await detect();
        if (sequence !== settingsRead.current) return false;
        if (!data.channels.chat.configured && found.some(a => a.installed)
          && data.settings.find(r => r.key === "chat_backend")?.value !== "agent"
          && !data.settings.find(r => r.key === "chat_backend")?.locked)
          setDraft(current => ({ chat_backend: "agent", ...current }));
      }
      settingsLoaded.current = true;
      return true;
    } catch {
      if (sequence === settingsRead.current) setLoadError(t("未能读取已保存的设置，请重试。", "Saved settings could not be loaded. Please retry."));
      return false;
    } finally { if (sequence === settingsRead.current) setLoadingSettings(false); }
  }
  useEffect(() => {
    // Resume reads current saved values without resetting the local draft,
    // its test results, or repeating the initial Agent suggestion.
    if (active && !actionGate.current)
      load(!settingsLoaded.current).catch((e) => { setError(String(e)); setDetecting(false); });
  }, [active]);
  useEffect(() => () => { settingsRead.current++; detectionAbort.current?.abort(); }, []);
  const row = (key: string) => rows.find((r) => r.key === key);
  const value = (key: string) =>
    key in draft ? draft[key] : row(key)?.secret ? "" : (row(key)?.value ?? "");
  const embedBackend = String(value("embed_backend") || "endpoint");
  const activeEmbedBackend = String(row("embed_backend")?.active_value ?? row("embed_backend")?.value ?? "endpoint");
  const localSelected = embedBackend === "local";
  const localActive = activeEmbedBackend === "local";
  const localUnavailable = localSelected && !localRuntime?.supported;
  const agentPreference = String(value("chat_agent") || "auto");
  const selectedAgent = agentPreference === "auto" ? agents.find(a => a.installed) : agents.find(a => a.id === agentPreference && a.installed);
  const agentUnavailable = value("chat_backend") === "agent" && (detecting || !selectedAgent || !!detectionError);
  const manualEdits = useRef(new Set<string>());
  useEffect(() => {
    // A failed discovery has not established a new agent identity. Keep the
    // last known identity and any manual draft until detection succeeds.
    if (detecting || detectionError || !selectedAgent) return;
    const id = selectedAgent.id;
    const previous = lastAgent.current;
    lastAgent.current = { preference: agentPreference, id };
    if (previous?.preference === "auto" && agentPreference === "auto" && previous.id !== id) {
      if (previous.id && !preserveDetectionDraft.current) {
        agentModels.current[previous.id] = String(value("chat_agent_model"));
        agentEfforts.current[previous.id] = String(value("chat_agent_reasoning_effort"));
      }
      // A model the user typed while detection was in flight outranks the
      // remembered value for the newly detected agent.
      if (!preserveDetectionDraft.current && !manualEdits.current.has(id)) {
        setDraft(current => ({ ...current,
          ...(!row("chat_agent_model")?.locked ? { chat_agent_model: agentModels.current[id] || "" } : {}),
          ...(!row("chat_agent_reasoning_effort")?.locked ? { chat_agent_reasoning_effort: agentEfforts.current[id] || "" } : {}),
        }));
      }
      setResults(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== "chat")));
      setChannelFeedback(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== "chat")));
    }
  }, [selectedAgent?.id, agentPreference, detecting, detectionError]);
  const change = (key: string, next: unknown) => {
    // Secret inputs are intentionally blank even when a key is saved. Clearing
    // one is an explicit edit, not a repeat of the displayed empty value.
    if (next === value(key) && !row(key)?.secret) return;
    if (key === "chat_agent_model" || key === "chat_agent_reasoning_effort" || key.endsWith("_model")) {
      manualEdits.current.add(selectedAgent?.id || agentPreference);
      agentEditVersion.current++;
    }
    if (key === "chat_agent") {
      agentModels.current[selectedAgent?.id || agentPreference] = String(value("chat_agent_model"));
      agentEfforts.current[selectedAgent?.id || agentPreference] = String(value("chat_agent_reasoning_effort"));
    }
    const nextAgent = next === "auto" ? agents.find(agent => agent.installed)?.id || "auto" : String(next);
    setDraft((d) => {
      const changed = {
      ...d,
      [key]: next,
      ...(key === "chat_agent" && !row("chat_agent_model")?.locked
        ? { chat_agent_model: agentModels.current[nextAgent] || "" } : {}),
      ...(key === "chat_agent" && !row("chat_agent_reasoning_effort")?.locked
        ? { chat_agent_reasoning_effort: agentEfforts.current[nextAgent] || "" } : {}),
      ...(key === "chat_agent_model" && next !== value(key) && !row("chat_agent_reasoning_effort")?.locked
        ? { chat_agent_reasoning_effort: "" } : {}),
      ...(key.endsWith("_allow_no_key") && next
        ? { [key.replace("_allow_no_key", "_api_key")]: "" }
        : {}),
      };
      return Object.fromEntries(Object.entries(changed).filter(([name, updated]) =>
        row(name)?.secret || JSON.stringify(updated) !== JSON.stringify(row(name)?.value ?? "")));
    });
    setNotice("");
    setChannelFeedback(current => Object.fromEntries(Object.entries(current).filter(([channel]) => !connectionField(key, channel))));
    setResults(current => Object.fromEntries(Object.entries(current).filter(([channel]) =>
      !connectionField(key, channel))));
    setConsent(false);
  };
  async function run(name: string, work: () => Promise<void>) {
    if (actionGate.current) return;
    actionGate.current = true;
    setBusy(name);
    setError("");
    if (name !== "reload") setNotice("");
    try {
      await work();
    } catch (e) {
      setError(String(e));
    } finally {
      actionGate.current = false;
      setBusy("");
    }
  }
  async function test(channel: string, saveAfter = false) {
    await run(channel, async () => {
      setTestingAndSaving(saveAfter);
      setChannelFeedback(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== channel)));
      const payload = channelPayload(channel);
      setResults(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== channel)));
      let data: Record<string, Probe>;
      try {
        if (channel === "chat" && value("chat_backend") === "agent") {
          const found = await detect();
          const actual = agentPreference === "auto" ? found.find(agent => agent.installed) : found.find(agent => agent.id === agentPreference && agent.installed);
          if (!actual || actual.id !== selectedAgent?.id || actual.path !== selectedAgent?.path)
            throw new Error(t("本机 Agent 已变化，请确认当前 Agent 和模型后重新测试。", "The detected agent changed. Check the current agent and model, then test again."));
        }
        data = await post<Record<string, Probe>>("/admin/settings/test", { ...payload, channel });
        if (!data[channel]) throw new Error(t("没有收到测试结果，请重试。", "No test result received. Please retry."));
      } catch (e) {
        setResults(current => ({ ...current, [channel]: { ok: false, model: "", error: String(e) } }));
        return;
      }
      setResults((r) => ({ ...r, [channel]: data[channel] }));
      setProfileRevision(value => value + 1);
      if (saveAfter && data[channel]?.ok && data[channel]?.dim_matches !== false) {
        await persistChannel(channel, payload);
        return;
      }
      await reloadSaved();
    });
  }
  async function persistChannel(channel: string, payload: Record<string, unknown>) {
    try {
      await api("/admin/settings", { method: "PUT", body: JSON.stringify({ values: payload, verified_channel: channel }) });
    } catch (e) {
      if (e instanceof ApiError && e.details?.code === "connection_proof_changed") {
        setResults(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== channel)));
        setChannelFeedback(current => ({ ...current, [channel]: { saved: false, text: t(
          "连接配置与先前的测试不再匹配。草稿已保留，请核对当前设置后再测试。",
          "The earlier test no longer matches these settings. Your draft is retained. Review the connection and test again.",
        ) } }));
        await reloadSaved();
        return false;
      }
      setChannelFeedback(current => ({ ...current, [channel]: { saved: false, text: t("连接测试成功，但配置未保存。请重试保存，无需再次测试。", "Connection passed, but settings were not saved. Retry saving without another test.") + " " + String(e) } }));
      return false;
    }
    acknowledgeSaved(payload);
    setChannelFeedback(current => ({ ...current, [channel]: { saved: true, text: channel === "chat"
      ? t("连接已验证并保存，可以开始生成摘要。", "Connection verified and saved. Ready to generate summaries.")
      : t("向量连接已验证并保存；如有配置变更，请继续应用向量配置。", "Embedding connection verified and saved. Apply any embedding configuration changes below.") } }));
    await reloadSaved();
    return true;
  }
  async function saveChannel(channel: string) {
    if (!channelPassed(channel)) return;
    setTestingAndSaving(false);
    await run(`save-${channel}`, async () => {
      await persistChannel(channel, channelPayload(channel));
    });
  }
  async function save() {
    await run("save", async () => {
      await api("/admin/settings", { method: "PUT", body: JSON.stringify({ values: draft }) });
      acknowledgeSaved(draft);
      setNotice(
        t(
          "配置已保存，重新打开仍会保留。连接状态显示在各模型下方。",
          "Settings saved and retained when you reopen the app. See each model's connection status below.",
        ),
      );
      await reloadSaved();
    });
  }
  async function reloadSaved() {
    const loaded = await load();
    let refreshed = false;
    try { await refresh(); refreshed = true; } catch { /* Saved values and successful test results remain usable. */ }
    setNeedsReload(!loaded || !refreshed);
    if (loaded) setProfileRevision(value => value + 1);
    return loaded && refreshed;
  }
  async function profileApplied(result: AppliedProfile) {
    const channel = result.profile.channel;
    setRows(result.settings);
    setDraft(previous => Object.fromEntries(Object.entries(previous).filter(([key]) => !connectionField(key, channel))));
    setResults(previous => Object.fromEntries(Object.entries(previous).filter(([key]) => key !== channel)));
    setChannelFeedback(previous => ({ ...previous, [channel]: { saved: true, text: result.restart_required.length && channel === "embed"
      ? t("连接已切换并保存。请在下方应用向量配置；已有索引仍按原配置运行。", "Connection switched and saved. Apply embedding settings below; the current index still uses its original settings.")
      : result.profile.tested ? t("连接已切换并保存，无需再次测试。", "Connection switched and saved; no repeat test is needed.")
      : t("连接已切换并保存，请测试后使用。", "Connection switched and saved. Test it before use.") } }));
    await reloadSaved();
  }
  function acknowledgeSaved(values: Record<string, unknown>) {
    setRows(current => current.map(item => item.key in values ? { ...item,
      value: item.secret ? "" : values[item.key], set: Boolean(values[item.key]), source: "file" } : item));
    setDraft(current => Object.fromEntries(Object.entries(current).filter(([key]) => !(key in values))));
  }
  const field = (key: string, label: string, type = "text", hint?: string) => (
    <label className="field" key={key}>
      <span>
        {label}
        {row(key)?.locked && <small>{t("环境变量控制", "Environment controlled")}</small>}
      </span>
      <input
        name={key}
        type={type}
        value={String(value(key))}
        disabled={!!busy || loadingSettings || !rows.length || row(key)?.locked}
        autoComplete={type === "password" ? "new-password" : "off"}
        spellCheck={false}
        placeholder={
          row(key)?.secret && row(key)?.set
            ? t("已保存 · 留空保留，输入替换", "Saved · leave untouched to keep")
            : hint
        }
        onChange={(e) => {
          // An emptied number field means "unset", not "zero": sending 0 for
          // a cleared timeout or dimension is a value the user never chose.
          const raw = e.target.value;
          change(key, type === "number" ? (raw === "" ? "" : Number(raw)) : raw);
        }}
      />
      {type === "password" && row(key)?.set && !row(key)?.locked && (
        <CapsuleButton
          className="text-button"
          disabled={!!busy}
          onClick={() => change(key, "")}
          type="button"
        >
          {t("清除已保存的密钥", "Clear saved key")}
        </CapsuleButton>
      )}
    </label>
  );
  const modelPicker = (channel: string, local = false) => {
    const key = local ? "chat_agent_model" : `${channel}_model`;
    const payload = { channel, ...Object.fromEntries(Object.entries(draft).filter(([key]) => key.startsWith(`${channel}_`))), ...(local ? { chat_agent: selectedAgent?.id || agentPreference } : {}) };
    const identity = local ? JSON.stringify([agentPreference, selectedAgent?.path, selectedAgent?.id])
      : JSON.stringify([value(`${channel}_base_url`), value(`${channel}_api_key`), value(`${channel}_allow_no_key`)]);
    return <ModelPicker key={local ? "agent" : channel} name={key} value={String(value(key))}
      connectionTested={Boolean(setup?.channels[channel]?.tested && !channelDirty(channel))}
      onChange={next => change(key, next)} payload={payload} identity={identity}
      onCatalogChange={channel === "chat" ? setChatCatalog : undefined}
      agent={local ? selectedAgent?.id || agentPreference : undefined} autoLoad={local && !agentUnavailable}
      disabled={!!busy || loadingSettings || !!row(key)?.locked}/>;
  };
  if (!rows.length) return <section className="models settings-loading" aria-busy={loadingSettings}>
    {loadingSettings ? <p role="status"><LoaderCircle className="spin" size={18}/>{t("正在读取连接设置…", "Loading connection settings…")}</p>
      : <><p className="error" role="alert">{loadError}</p><CapsuleButton className="secondary" onClick={() => load(true)}><RefreshCw size={16}/>{t("重新读取设置", "Reload settings")}</CapsuleButton></>}
  </section>;
  return (
    <section className="models">
      {showHeading && <div className="section-heading">
        <h2>{t("连接你已经在用的 AI", "Connect the AI you already use")}</h2>
        <p>
          {t(
            "摘要可直接使用本机已登录的 Agent，也可连接 API。向量模型仅用于可选的语义检索。",
            "Use an installed, signed-in agent or a chat API for summaries. Embeddings are optional and only needed for semantic search.",
          )}
        </p>
      </div>}
      {loadError && <div className="error" role="alert">{loadError}<CapsuleButton className="text-button" onClick={() => load()}>{t("重新读取设置", "Reload settings")}</CapsuleButton></div>}
      <div className="model-columns">
        {["chat", "embed"].map((channel) => (
          <section className={`model-panel model-${channel}`} key={channel}>
            <div className="model-intro">
              <header>
                <h3>
                  {channel === "chat" ? <MessageCircle size={20} /> : <Network size={20} />}
                  {channel === "chat"
                    ? t("阅读摘要", "Reading summaries")
                    : t("向量模型", "Embedding model")}
                </h3>
                <span className="quiet">{channelStatus(channel)}</span>
              </header>
              <p className="model-purpose">{channel === "chat"
                ? t("用于生成摘要与检索意图，选择一种接入方式即可。", "Generates summaries and search intents. Choose one provider below.")
                : t("可选 · 用于按含义查找。普通关键词搜索和摘要不需要向量模型。", "Optional · Find pages by meaning. Keyword search and summaries do not require embeddings.")}</p>
            </div>
            {channel === "embed" && <div className="embedding-backend" data-active-backend={activeEmbedBackend}>
              <p><strong>{t("当前后端：", "Active backend: ")}</strong>{localActive
                ? t("进程内本地模型 · Sentence Transformers", "In-process local model · Sentence Transformers")
                : t("模型端点 · HTTP API", "Model endpoint · HTTP API")}</p>
              {embedBackend !== activeEmbedBackend && <p className="embedding-pending">{localSelected
                ? t("准备切换到进程内本地模型", "Switching to an in-process local model")
                : t("准备切换到模型端点", "Switching to a model endpoint")} · {"embed_backend" in draft
                  ? t("尚未保存，需重新测试", "Unsaved; a fresh test is required") : t("已保存，尚未应用", "Saved; not applied yet")}</p>}
              {(localSelected || localActive) && <div className="local-embedding-runtime" role="status" data-runtime-reason={localRuntime?.reason || "unknown"}>
                <p>{!localRuntime ? t("服务尚未返回本地模型的运行状态，请重新读取设置。", "The service has not reported local model support. Reload settings.")
                  : localRuntime.supported ? t("当前环境支持进程内本地模型。配置模型后仍需测试，运行支持不代表模型已经可用。", "This environment supports in-process local models. Configure and test a model to verify it is ready.")
                    : localRuntime.reason === "desktop-unavailable" ? t("此桌面安装包不包含 Sentence Transformers，无法运行进程内本地向量模型。", "This desktop package does not include Sentence Transformers and cannot run in-process local embeddings.")
                      : t("当前服务环境缺少 Sentence Transformers，进程内本地向量模型暂不可用。", "Sentence Transformers is missing from this service environment. In-process local embeddings are unavailable.")}</p>
                {localSelected && <CapsuleButton type="button" className="secondary" disabled={!!busy || loadingSettings || !!row("embed_backend")?.locked}
                  onClick={() => change("embed_backend", "endpoint")}>{t("切换到模型端点", "Switch to model endpoint")}<ExternalLink size={15}/></CapsuleButton>}
                {!localRuntime && <CapsuleButton type="button" className="text-button" disabled={!!busy || loadingSettings} onClick={() => load()}>{t("重新读取设置", "Reload settings")}</CapsuleButton>}
              </div>}
              <p className="embedding-backend-hint">{t("Ollama 是通过 HTTP 连接的模型端点。切换后需重新测试、保存并应用；向量空间变化时，使用下方备份与重建确认。", "Ollama connects through an HTTP model endpoint. Test, save and apply any change; confirm backup and rebuild below when the vector space changes.")}</p>
            </div>}
            <div className="model-fields">
              {channel === "chat" && <label className="field">{t("摘要来源", "Summary provider")}
                <select aria-label={t("摘要来源", "Summary provider")} value={String(value("chat_backend") || "endpoint")}
                  disabled={!!busy || row("chat_backend")?.locked} onChange={e => change("chat_backend", e.target.value)}>
                  <option value="agent">{t("本机 Agent · 使用已有登录", "Local agent · existing sign-in")}</option>
                  <option value="endpoint">{t("API 服务", "API endpoint")}</option>
                </select>
              </label>}
              {channel === "embed" && localSelected ? <>
                {field("local_embed_path", t("本地模型 ID 或目录", "Local model ID or directory"))}
                {field("embed_dim", t("向量维度", "Dimensions"), "number")}
              </> : channel === "chat" && value("chat_backend") === "agent" ? <>
                <label className="field">{t("选择 Agent", "Agent")}
                  <select aria-label={t("选择 Agent", "Agent")} value={String(value("chat_agent") || "auto")}
                    disabled={!!busy || row("chat_agent")?.locked} onChange={e => change("chat_agent", e.target.value)}>
                    <option value="auto">{selectedAgent && agentPreference === "auto" ? t(`自动选择 · ${selectedAgent.name}`, `Automatic · ${selectedAgent.name}`) : t("自动选择已检测到的 Agent", "Automatically select a detected agent")}</option>
                    {agents.map(a => <option key={a.id} value={a.id}>{a.name}{a.installed ? t(" · 已检测到", " · detected") : t(" · 未检测到", " · not detected")}</option>)}
                    {agentPreference !== "auto" && !agents.some(a => a.id === agentPreference) && <option value={agentPreference}>{agentPreference}</option>}
                  </select>
                </label>
                <div className="agent-discovery">
                  <p className="agent-detection" role="status">{detecting ? t("正在检测本机 Agent…", "Detecting local agents…") : detectionError || (selectedAgent
                    ? setup?.channels.chat.tested && !channelDirty("chat")
                      ? t(`使用 ${selectedAgent.name} · 已保存的连接可直接使用。`, `Using ${selectedAgent.name} · your saved connection is ready.`)
                      : t(`将使用 ${selectedAgent.name}，连接状态以测试结果为准。`, `Will use ${selectedAgent.name}. Test the connection to verify access.`)
                    : agentPreference === "auto" ? t("未检测到 CLI。支持 Codex、Claude Code 和 OpenCode。安装并登录后重新检测。", "No CLI detected. Codex, Claude Code and OpenCode are supported. Install, sign in and retry detection.")
                    : t("未检测到所选 Agent，请安装后重试，或选择其他 Agent。", "Selected agent not detected. Install it or choose another agent."))}</p>
                  <CapsuleButton className="text-button" disabled={!!busy || detecting} onClick={async () => {
                    setResults(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== "chat")));
                    setChannelFeedback(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== "chat")));
                    await detect(); await refresh();
                  }}><RefreshCw size={14} className={detecting ? "spin" : ""}/>{t("重新检测", "Detect again")}</CapsuleButton>
                </div>
                <div className="model-selection">
                {modelPicker("chat", true)}
                <ReasoningSettings agent={selectedAgent?.id || agentPreference} model={String(value("chat_agent_model"))}
                  value={String(value("chat_agent_reasoning_effort"))} extraBody="" catalog={chatCatalog}
                  disabled={!!busy || loadingSettings || !!row("chat_agent_reasoning_effort")?.locked}
                  onChange={next => change("chat_agent_reasoning_effort", next)}/>
                </div>
              </> : <>
                {field(`${channel}_base_url`, t("服务地址", "Base URL"), "url", "https://api.openai.com/v1")}
                {field(`${channel}_api_key`, "API Key", "password")}
                {channel === "chat" ? <div className="model-selection">{modelPicker(channel)}
                <ReasoningSettings model={String(value("chat_model"))}
                  baseUrl={String(value("chat_base_url"))} value="" extraBody={String(value("chat_extra_body"))}
                  catalog={chatCatalog} disabled={!!busy || loadingSettings || !!row("chat_extra_body")?.locked}
                  onChange={next => change("chat_extra_body", next)}/></div> : modelPicker(channel)}
                {channel === "embed" && field("embed_dim", t("向量维度", "Dimensions"), "number")}
              </>}
            </div>
            {!channelDirty(channel) && setup?.channels[channel]?.tested && <div className="connection-saved" role="status">
              <Check size={17} aria-hidden="true"/><div><strong>{t("已保存，可以直接使用", "Saved and ready to use")}</strong>
                {setup.channels[channel].tested_model && <span className="connection-saved-model">{setup.channels[channel].tested_model}</span>}
                <p>{t("重新打开无需再选模型或测试。更改连接、模型或思考档位后才需要重新验证。", "No need to reselect or retest when reopening. Verify again after changing the connection, model or thinking level.")}</p>
              </div>
            </div>}
            {!channelDirty(channel) && setup?.channels[channel]?.validation === "changed" && <p className="hint connection-changed" role="status">{t("当前连接与上次测试不一致。请核对模型、思考档位以及 Agent 默认配置，再测试一次。", "This connection differs from the last test. Check the model, thinking level and inherited agent settings, then test once.")}</p>}
            <div className="model-test">
              <CapsuleButton className="secondary" disabled={!!busy || !rows.length || (channel === "chat" && agentUnavailable) || (channel === "embed" && localUnavailable)} onClick={() => test(channel)}>
                {busy === channel && !testingAndSaving ? <LoaderCircle className="spin" /> : <FlaskConical />}
                {t("测试连接", "Test connection")}
              </CapsuleButton>
              <CapsuleButton className="primary" disabled={!!busy || !rows.length || loadingSettings
                || (!channelDirty(channel) && channelPassed(channel) && Boolean(setup?.channels[channel]?.tested))
                || (channel === "chat" && agentUnavailable) || (channel === "embed" && localUnavailable)}
                onClick={() => channelPassed(channel) ? saveChannel(channel) : test(channel, true)}>
                {(busy === channel && testingAndSaving) || busy === `save-${channel}` ? <LoaderCircle size={16} className="spin"/> : <Check size={16}/>}
                {busy === `save-${channel}` ? t("正在保存…", "Saving…") : channelPassed(channel)
                  ? !channelDirty(channel) && setup?.channels[channel]?.tested ? t("已保存", "Saved") : t("保存连接", "Save connection")
                  : t("测试并保存", "Test and save")}
              </CapsuleButton>
              {results[channel] && (
                <div
                  role="status"
                  className={
                    results[channel].ok && results[channel].dim_matches !== false
                      ? "test-result"
                      : "error"
                  }
                >
                  {results[channel].ok ? (
                    <>
                      <Check size={16} />
                      {t("连接成功", "Connected")} · {results[channel].ms} ms
                      {channel === "chat" && <span className="tested-model">{results[channel].model}</span>}
                      {channel === "embed" && (
                        <>
                          {" "}
                          · {results[channel].dim} {t("维", "dimensions")}
                        </>
                      )}
                    </>
                  ) : (
                    results[channel].error
                  )}
                  {results[channel].dim_matches === false && !!results[channel].dim && (
                    <p>
                      {t(
                        "实测维度与配置不一致，请修改后重新测试。",
                        "Measured dimensions differ. Update the value and test again.",
                      )}{" "}
                      <CapsuleButton
                        className="text-button"
                        onClick={() => change("embed_dim", results[channel].dim)}
                      >
                        {t("采用实测维度", "Use measured dimensions")}
                      </CapsuleButton>
                    </p>
                  )}
                  {results[channel].warning && <p role="alert">{results[channel].warning}</p>}
                </div>
              )}
              {channelFeedback[channel] && <div className={channelFeedback[channel].saved ? "notice connection-feedback" : "error connection-feedback"} role={channelFeedback[channel].saved ? "status" : "alert"}>
                <p>{channelFeedback[channel].text}</p>
                {channel === "chat" && channelFeedback[channel].saved && onSummarize && <CapsuleButton type="button" className="text-button" onClick={onSummarize}>{t("前往生成摘要", "Start generating summaries")}</CapsuleButton>}
              </div>}
            </div>
            <ModelProfiles channel={channel as "chat" | "embed"} values={channelPayload(channel)}
              revision={String(profileRevision)} hasDraft={channelDirty(channel)} disabled={!!busy || loadingSettings || !rows.length}
              run={run} onApplied={profileApplied}/>
            {channel === "chat" && value("chat_backend") === "agent" && <div className="model-options">
              <p className="hint">{t("使用已有登录，无需再填 Key。摘要会发送到所选 Agent 的模型服务。", "Uses your existing sign-in. Summaries are sent to the selected agent's model service.")}</p>
              <details className="agent-details">
                <summary>{t("超时与安装位置", "Timeout and installation paths")}</summary>
                {field("chat_agent_timeout", t("单次超时（秒）", "Request timeout (seconds)"), "number", "180")}
                <ul className="agent-paths">{agents.map(agent => <li key={agent.id}><strong>{agent.name}</strong><span>{agent.path || (agent.installed ? t("已检测到", "Detected") : t("未检测到", "Not detected"))}</span></li>)}</ul>
              </details>
            </div>}
            {!(channel === "chat" && value("chat_backend") === "agent") && !(channel === "embed" && localSelected) && <div className="model-options">
              <label className="check">
                <input
                  type="checkbox"
                  checked={Boolean(value(`${channel}_allow_no_key`))}
                  disabled={!!busy || row(`${channel}_allow_no_key`)?.locked}
                  onChange={(e) => change(`${channel}_allow_no_key`, e.target.checked)}
                />
                {t("连接本机服务，不使用 Key", "Use a local service without a key")}
              </label>
              <p className="hint">
                {t(
                  "免 Key 仅接受 localhost、127.0.0.1 或 ::1。Ollama 可用 http://127.0.0.1:11434/v1。",
                  "Keyless access only accepts localhost, 127.0.0.1 or ::1. Ollama: http://127.0.0.1:11434/v1.",
                )}
              </p>
              {channel === "embed" && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={Boolean(value("embed_send_dimensions"))}
                    disabled={!!busy || row("embed_send_dimensions")?.locked}
                    onChange={(e) => change("embed_send_dimensions", e.target.checked)}
                  />
                  {t("在请求中指定维度", "Send dimensions in requests")}
                </label>
              )}
            </div>}
          </section>
        ))}
      </div>
      <SummaryPreferences preference={String(value("summary_language") || "auto")}
        prompt={String(value("summary_prompt"))} defaults={summaryDefaults}
        disabled={!!busy || loadingSettings} languageLocked={!!row("summary_language")?.locked}
        promptLocked={!!row("summary_prompt")?.locked}
        dirty={"summary_language" in draft || "summary_prompt" in draft}
        onChange={change} onSave={() => run("summary", async () => {
          const values = Object.fromEntries(Object.entries(draft).filter(([key]) =>
            key === "summary_language" || key === "summary_prompt"));
          await api("/admin/settings", { method: "PUT", body: JSON.stringify({ values }) });
          acknowledgeSaved(values);
          setNotice(t("摘要设置已保存，下次生成时生效。已保存的内容可勾选后重新生成。",
            "Summary settings saved for the next generation. Select saved items to regenerate them."));
          await reloadSaved();
        })}/>
      <ProcessingPreferences settings={rows} disabled={!!busy || loadingSettings || !!loadError}
        onSave={async values => {
          if (actionGate.current) throw new Error(t("另一项设置操作正在进行，请稍后再保存。", "Another settings operation is in progress. Save again after it finishes."));
          actionGate.current = true;
          setBusy("processing"); setError("");
          try {
            await api("/admin/settings", { method: "PUT", body: JSON.stringify({ values }) });
            acknowledgeSaved(values);
            await reloadSaved();
          } finally { actionGate.current = false; setBusy(""); }
        }}/>
      <details className="advanced">
        <summary>
          {t("高级聊天参数与隐私排除", "Advanced chat options and privacy exclusions")}
        </summary>
        {field(
          "chat_extra_body",
          t("额外参数（JSON 对象）", "Extra chat parameters (JSON object)"),
        )}
        {field(
          "chat_model_fallbacks",
          t("备用聊天模型（逗号分隔）", "Fallback chat models (comma separated)"),
        )}
        {field(
          "privacy_excluded_domains",
          t(
            "不抓取、不发送给模型的站点（逗号分隔）",
            "Domains excluded from fetching and models (comma separated)",
          ),
        )}
      </details>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="notice">
          {notice}
        </p>
      )}
      <div className="form-actions">
        <CapsuleButton className="primary" disabled={!!busy || !Object.keys(draft).length} isPending={busy === "save"} onClick={save}>
          {busy === "save" ? <LoaderCircle className="spin" /> : <Save />}
          {busy === "save" ? t("正在保存…", "Saving…") : t("保存配置", "Save settings")}
        </CapsuleButton>
        {hasDraft && <CapsuleButton className="secondary" disabled={!!busy} onClick={() => { setDraft({}); setResults({}); setChannelFeedback({}); setError(""); setNotice(""); setConsent(false); agentModels.current = {}; agentEfforts.current = {}; manualEdits.current.clear(); }}>{t("放弃修改", "Discard changes")}</CapsuleButton>}
        <span className="hint">
          {t(
            "测试只发送固定测试句，不发送书签。",
            "Tests send fixed sample text, never your bookmarks.",
          )}
        </span>
      </div>
      {needsReload && <div className="settings-read-recovery" role="status">
        <p>{t("状态未能完整刷新。已保存的配置和测试结果仍保留，请重新读取设置后继续。", "Status could not fully refresh. Saved settings and test results are retained. Reload settings to continue.")}</p>
        <CapsuleButton type="button" className="secondary" disabled={!!busy} onClick={() => run("reload", async () => { await reloadSaved(); })}>
          <RefreshCw size={16}/>{t("重新读取设置状态", "Reload settings status")}
        </CapsuleButton>
      </div>}
      {(setup?.pending_apply || setup?.vector_compatible === false) && (
        <section className="apply-panel">
          <h3>{t("应用向量配置", "Apply embedding settings")}</h3>
          {hasDraft && (
            <p className="hint">
              {t(
                "请先保存可见草稿，再测试并应用。",
                "Save the visible draft before testing and applying it.",
              )}
            </p>
          )}
          <p>
            {t(
              "如果向量空间发生变化，会先备份数据库，再清理旧向量。书签和原文会保留，之后需重新索引。",
              "If the vector space changes, the database is backed up before old vectors are cleared. Bookmarks and page text stay; indexing must run again.",
            )}
          </p>
          <label className="check">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            {t("我确认备份并在需要时重建向量", "I confirm backup and vector rebuild when needed")}
          </label>
          <CapsuleButton
            className="secondary"
            disabled={!!busy || hasDraft || !consent || !setup.channels.embed.tested}
            onClick={() =>
              run("apply", async () => {
                const result = await post<{ backup: string | null }>("/admin/settings/apply", {
                  confirm_rebuild: consent,
                });
                setNotice(
                  result.backup
                    ? `${t("备份已保存：", "Backup saved: ")}${result.backup}`
                    : t("配置已应用", "Settings applied"),
                );
                setConsent(false);
                await reloadSaved();
              })
            }
          >
            {t("应用已测试的配置", "Apply tested settings")}
          </CapsuleButton>
        </section>
      )}
    </section>
  );
}

export function ExtensionSettings({ active = true }: { active?: boolean }) {
  const t = useText();
  const [copied, setCopied] = useState("");
  const [connected, setConnected] = useState<boolean | null>(null);
  const [reading, setReading] = useState(false);
  const [readError, setReadError] = useState("");
  const currentRead = useRef<AbortController | null>(null);
  async function refresh() {
    if (!active || currentRead.current) return;
    const request = new AbortController();
    currentRead.current = request;
    setReading(true);
    try {
      const data = await api<{ recently_connected: boolean }>("/admin/extension-status", { signal: request.signal });
      if (request.signal.aborted || currentRead.current !== request) return;
      if (!data || typeof data.recently_connected !== "boolean") throw new Error("Invalid extension status response");
      setConnected(data.recently_connected);
      setReadError("");
    } catch (error) {
      if (!request.signal.aborted && currentRead.current === request) setReadError(String(error));
    } finally {
      if (currentRead.current === request) {
        currentRead.current = null;
        setReading(false);
      }
    }
  }
  useEffect(() => {
    if (!active) return;
    void refresh();
    const timer = setInterval(() => void refresh(), 5000);
    return () => {
      clearInterval(timer);
      currentRead.current?.abort();
      currentRead.current = null;
      setReading(false);
    };
    // The read belongs to this visible category; localized copy renders below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);
  async function copy(value: string, name: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(name);
    } catch {
      setCopied(t("无法复制，请手动选择。", "Copy unavailable; select the text manually."));
    }
  }
  return (
    <section className="extension-settings">
      <h2>{t("连接浏览器扩展", "Connect the browser extension")}</h2>
      <div className="extension-status-row">
        <p role="status" className="extension-connection-status">
          {connected === null
            ? readError ? t("扩展连接状态尚未确认。", "The extension connection state has not been confirmed.")
              : t("正在读取扩展连接状态…", "Reading the extension connection state…")
            : readError ? connected
              ? t("上次成功读取：扩展最近已连接此书库。", "Last confirmed state: the extension recently connected to this library.")
              : t("上次成功读取：尚未收到最近的扩展连接。", "Last confirmed state: no recent extension connection was received.")
              : connected
                ? t("扩展最近已连接此书库", "Extension recently connected to this library")
                : t("尚未收到扩展连接。安装并配对后，在扩展中执行一次操作。",
                    "No extension connection received. After installing and pairing, perform an action in the extension.")}
        </p>
        <CapsuleButton type="button" className="secondary" disabled={reading || !active} onClick={() => void refresh()}>
          {reading ? <LoaderCircle className="spin" size={16}/> : <RefreshCw size={16}/>}
          {reading ? t("正在读取…", "Reading…") : t("重新读取扩展状态", "Reload extension status")}
        </CapsuleButton>
      </div>
      {readError && <div className="extension-status-error" role="alert">
        <p>{t("暂时无法读取扩展状态。配对设置仍保留，请重新读取状态。", "The extension status could not be read. Pairing settings are retained; reload the status.")}</p>
        <details><summary>{t("查看原因", "View reason")}</summary><p>{readError}</p></details>
      </div>}
      <p>
        {t(
          "扩展帮助保存页面，并在你启用后读取需要浏览器的页面。请从测试产物下载扩展，在浏览器扩展管理页开启开发者模式并加载解压后的文件夹。",
          "The extension saves pages and, when enabled, reads pages that need a browser. Download it from the preview artifacts, enable developer mode in your browser and load the extracted folder.",
        )}
      </p>
      <a href="https://github.com/88lin/facetmark/actions" target="_blank" rel="noreferrer">
        {t("查看扩展下载与构建", "Extension downloads and builds")}
        <ExternalLink size={14} />
      </a>
      <div className="pairing-row">
        <code>{location.origin}</code>
        <CapsuleButton
          className="secondary"
          onClick={() => copy(location.origin, t("地址已复制", "URL copied"))}
        >
          <Copy />
          {t("复制地址", "Copy URL")}
        </CapsuleButton>
        <CapsuleButton
          className="secondary"
          onClick={() => copy(getToken(), t("配对令牌已复制", "Pairing token copied"))}
        >
          <Copy />
          {t("复制配对令牌", "Copy pairing token")}
        </CapsuleButton>
      </div>
      <p className="hint">
        {t(
          "将地址和令牌粘贴到扩展设置中，再点击连接。扩展需要手动安装；端口以这里显示的地址为准。",
          "Paste the URL and token into extension settings and connect. Installation is manual; use the current port shown here.",
        )}
      </p>
      <p role="status">{copied}</p>
    </section>
  );
}

export function UpdateSettings() {
  const t = useText();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const updateGate = useRef(false);
  return (
    <section className="desktop-note">
      <h2>{t("桌面与更新", "Desktop and updates")}</h2>
      <p>
        {t(
          "开机启动、全局快捷键与退出位于系统托盘菜单。关闭窗口后任务继续运行。",
          "Launch at login, global shortcut and Quit are in the system tray menu. Tasks continue after the window closes.",
        )}
      </p>
      <p>
        {t(
          "预览安装包尚未签名，Windows 可能显示 SmartScreen 提示。更新由你下载和安装，不会自动替换应用。",
          "Preview installers are unsigned; Windows may show SmartScreen. You choose when to download and install an update.",
        )}
      </p>
      <div className="form-actions">
        <CapsuleButton
          className="secondary"
          disabled={busy}
          onClick={async () => {
            if (updateGate.current) return;
            updateGate.current = true;
            setBusy(true);
            setMessage(""); setError("");
            try {
              const data = await post<{
                current: string;
                latest: string | null;
                available: boolean;
              }>("/admin/updates/check", {});
              if (!data || typeof data.current !== "string" || !data.current.trim() || typeof data.available !== "boolean"
                || (data.latest === null ? data.available : typeof data.latest !== "string" || !data.latest.trim())) throw new Error("Invalid update check response");
              setMessage(
                data.latest
                  ? data.available
                    ? t(
                        `可用版本 ${data.latest}，当前 ${data.current}`,
                        `Version ${data.latest} available; current ${data.current}`,
                      )
                    : t(
                        `当前 ${data.current}，最新正式版本 ${data.latest}`,
                        `Current ${data.current}; latest release ${data.latest}`,
                      )
                  : t(
                      "尚无正式版本，请查看测试构建。",
                      "No stable release is available. See the preview builds.",
                    ),
              );
            } catch (e) {
              setError(String(e));
            } finally {
              updateGate.current = false;
              setBusy(false);
            }
          }}
        >
          {busy ? <LoaderCircle className="spin" /> : <ExternalLink />}
          {busy ? t("正在检查…", "Checking…") : t("检查更新", "Check for updates")}
        </CapsuleButton>
        <a
          href="https://github.com/88lin/facetmark/releases/latest"
          target="_blank"
          rel="noreferrer"
        >
          {t("正式版本下载", "Release downloads")}
          <ExternalLink size={14} />
        </a>
        <a
          href="https://github.com/88lin/facetmark/actions/workflows/ci.yml"
          target="_blank"
          rel="noreferrer"
        >
          {t("下载测试构建", "Download preview builds")}
          <ExternalLink size={14} />
        </a>
      </div>
      <p role="status">{message}</p>
      {error && <div className="update-status-error" role="alert">
        <p>{t("暂时无法检查更新，请重试或打开版本下载页。", "Updates could not be checked. Retry or open the release downloads.")}</p>
        <details><summary>{t("查看原因", "View reason")}</summary><p>{error}</p></details>
      </div>}
    </section>
  );
}
