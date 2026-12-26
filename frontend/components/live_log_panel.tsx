"use client";

import { useEffect, useState } from "react";
import {
  DeploymentEventRow, GhostShipDeployment, requestGhostShipApi, subscribeToDeploymentEventStream,
} from "@/lib/ghostship_api";

interface Props {
  environmentId: string;
  deployments: GhostShipDeployment[];
  selectedDeploymentId: string | null;
  onSelectDeployment: (id: string) => void;
  builds: {id: string; workflow_run_id: number; status: string; run_url: string | null; commit_sha: string}[];
}

const limit = 1000;

export function LiveLogPanel({environmentId, deployments, selectedDeploymentId, onSelectDeployment, builds}: Props) {
  const [mode, setMode] = useState("Application");
  const [pod, setPod] = useState("");
  const [pods, setPods] = useState<string[]>([]);
  const [previous, setPrevious] = useState(false);
  const [paused, setPaused] = useState(false);
  const [query, setQuery] = useState("");
  const [severity, setSeverity] = useState("");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<{id: string; text: string}[]>([]);
  const [events, setEvents] = useState<DeploymentEventRow[]>([]);
  const path = "/api/v1/environments/" + environmentId + "/logs";

  useEffect(() => {
    if (mode !== "Application") return;
    let current = true;
    async function refreshPods() {
      try {
        const data = await requestGhostShipApi<{pods: string[]}>(path + "?tail=1");
        if (!current) return;
        setPods(data.pods);
        if (pod && !data.pods.includes(pod)) setPod("");
      } catch {
        if (current) setNote("Could not refresh pods. Retrying.");
      }
    }
    void refreshPods();
    const interval = window.setInterval(refreshPods, 10000);
    return () => { current = false; window.clearInterval(interval); };
  }, [mode, path, pod]);

  const target = pod || pods[0];
  useEffect(() => {
    setLines([]);
    setNote("");
  }, [target, previous, path]);

  useEffect(() => {
    if (paused || mode !== "Application" || !target) return;
    const params = new URLSearchParams({pod: target, stream:"true", tail:"150", previous:String(previous)});
    const source = new EventSource(path + "?" + params);
    source.onopen = () => setNote("");
    source.addEventListener("gap", () => setNote("Some older lines expired from the pod tail."));
    source.addEventListener("log", (event) => {
      const frame = event as MessageEvent;
      const {line} = JSON.parse(frame.data);
      setLines(rows => rows.some(row => row.id === frame.lastEventId)
        ? rows : [...rows, {id: frame.lastEventId, text: line}].slice(-limit));
    });
    source.onerror = () => {
      if (previous) source.close();
      else setNote("Connection interrupted. Reconnecting…");
    };
    return () => source.close();
  }, [path, target, previous, paused, mode]);

  useEffect(() => { setEvents([]); }, [selectedDeploymentId]);
  useEffect(() => {
    if (!selectedDeploymentId || paused || mode !== "Deployment") return;
    return subscribeToDeploymentEventStream(selectedDeploymentId, event => {
      setNote("");
      setEvents(rows => rows.some(row => row.id === event.id) ? rows : [...rows, event].slice(-limit));
    }, () => setNote("Reconnecting to deployment events…"));
  }, [mode, selectedDeploymentId, paused]);

  const rows = mode === "Application" ? lines.map(row => row.text) :
    events.map(row => [row.created_at, row.severity, row.event_type, row.message].join(" "));
  const text = rows.filter(row => row.toLowerCase().includes(query.toLowerCase()) &&
    (!severity || new RegExp("\\b" + severity + "\\b", "i").test(row))).join("\n");

  async function copy() {
    try {
      if (navigator.clipboard) await navigator.clipboard.writeText(text);
      else {
        const area = document.createElement("textarea");
        area.value = text;
        document.body.append(area);
        try {
          area.select();
          if (!document.execCommand("copy")) throw new Error();
        } finally { area.remove(); }
      }
      setNote("Copied visible lines.");
    } catch { setNote("Clipboard unavailable. Select the text or download it."); }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([text], {type:"text/plain"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = mode.toLowerCase() + "-logs.txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="bento-tile tile-glass min-w-0 space-y-4 p-5 text-sm">
    <div className="flex flex-wrap gap-2">
      {["Application","Deployment","Build"].map(name =>
        <button key={name} className={name === mode ? "pill-primary" : "pill-btn"}
          onClick={() => {setMode(name); setNote(""); setPaused(false);}}>{name}</button>)}
    </div>
    {mode === "Build" ? <div className="space-y-3">
      <p>GitHub Actions stores build logs. Open a run to inspect its steps.</p>
      {!builds.length && <p>No build results received.</p>}
      {builds.map(build => <p key={build.id}>
        {build.commit_sha.slice(0,8)} · {build.status}{" "}
        {build.run_url && <a className="underline" target="_blank" rel="noopener noreferrer" href={build.run_url}>Run {build.workflow_run_id} ↗</a>}
      </p>)}
    </div> : <>
      {mode === "Application" ? <>
        <select aria-label="Pod" className="bento-input" value={pod} onChange={e=>setPod(e.target.value)}>
          <option value="">Automatic {target || "· no running pods"}</option>
          {pods.map(name=><option key={name}>{name}</option>)}
        </select>
        <label><input type="checkbox" checked={previous} onChange={e=>setPrevious(e.target.checked)}/> Previous crash</label>
      </> : <select className="bento-input" aria-label="Deployment" value={selectedDeploymentId || ""} onChange={e=>onSelectDeployment(e.target.value)}>
        {deployments.map(dep=><option key={dep.id} value={dep.id}>Release {dep.generation} · {dep.status}</option>)}
      </select>}
      <div className="flex flex-wrap gap-2">
        <input className="bento-input min-w-0 flex-1" aria-label="Search logs" placeholder="Search logs" value={query} onChange={e=>setQuery(e.target.value)}/>
        <select className="pill-btn" aria-label="Severity" value={severity} onChange={e=>setSeverity(e.target.value)}>
          <option value="">All levels</option><option value="error">Error</option><option value="warn(ing)?">Warning</option><option value="info">Info</option><option value="debug">Debug</option>
        </select>
        <button className="pill-btn" onClick={()=>setPaused(!paused)}>{paused?"Resume":"Pause"}</button>
        <button className="pill-btn" disabled={!text} onClick={copy}>Copy</button>
        <button className="pill-btn" disabled={!text} onClick={download}>Download</button>
      </div>
      {note && <p role="status">{note}</p>}
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-black/40 p-4 text-xs">{text || (rows.length ? "No matching lines." : previous && mode === "Application" ? "No previous container logs." : "Waiting for logs…")}</pre>
      <p className="text-xs text-muted">Up to {limit} lines retained. Application logs start with the latest 150 lines. Pausing can miss older lines.</p>
    </>}
  </section>;
}
