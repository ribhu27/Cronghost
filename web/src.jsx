import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Area, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Line, ComposedChart } from 'recharts';
import './style.css';

const METRICS = {
  artifact_bytes: ['Artifact size', 'B'],
  row_count: ['Row count', 'rows'],
  duration_ms: ['Duration', 'ms'],
};
const fmt = (n) => n == null ? '—' : n.toLocaleString(undefined, {maximumFractionDigits: 1});
const clock = (run) => new Date(run.started_ns / 1e6).toLocaleTimeString();
const date = (run) => new Date(run.started_ns / 1e6).toLocaleDateString(undefined, {month:'short',day:'numeric'});
const id = (value) => value.slice(0, 8);
const ok = (r) => r.status === 'GOOD';
const label = (r) => ({GOOD:'Healthy', FAILED:'Failed', SILENT_FAILURE:'Silent failure'}[r.status] || r.status);

async function get(path, signal) {
  const response = await fetch(path, {signal});
  if (!response.ok) throw Error('Request failed (' + response.status + ')');
  return response.json();
}

function useHistory(requested) {
  const [data, setData] = useState({jobs:[], runs:[], job:'', ready:false});
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function load() {
      try {
        const {jobs} = await get('/api/jobs', controller.signal);
        const job = jobs.find(j => j.name === requested)?.name || jobs[0]?.name || '';
        const {runs} = job ? await get('/api/runs?limit=100&job=' + encodeURIComponent(job), controller.signal) : {runs:[]};
        if (!controller.signal.aborted) {
          setData({jobs, runs, job, ready:true});
          setError('');
        }
      } catch (e) {
        if (!controller.signal.aborted) setError(e.message);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(load, 3000);
      }
    }
    load();
    return () => {controller.abort(); clearTimeout(timer);};
  }, [requested]);
  return {...data, error};
}

function Badge({run}) {
  return <span className={'badge ' + (ok(run) ? 'healthy' : 'failure')}><i/>{label(run)}</span>;
}

function Fingerprint({runs}) {
  const [metric, setMetric] = useState('artifact_bytes');
  const points = [...runs].reverse().map((r, i) => ({
    attempt:i+1, actual:r[metric], median:r.baseline[metric]?.median, run:r,
  }));
  return <section className="panel chart-panel">
    <div className="panel-head"><h2>Behavioral fingerprint</h2>
      <select aria-label="Chart metric" value={metric} onChange={e => setMetric(e.target.value)}>
        {Object.entries(METRICS).map(([k,[v]]) => <option key={k} value={k}>{v}</option>)}
      </select></div>
    <div className="legend"><span className="key"/>Observed <span className="key dashed"/>Baseline median</div>
    <div className="chart" role="img" aria-label={METRICS[metric][0] + ' by attempt, oldest to newest'}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={points} margin={{left:0,right:14,top:12,bottom:0}}>
          <defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#83dbc2" stopOpacity={0.23}/><stop offset="100%" stopColor="#83dbc2" stopOpacity={0.01}/></linearGradient></defs>
          <CartesianGrid vertical={false} stroke="#303936" strokeDasharray="3 4"/>
          <XAxis dataKey="attempt" tickLine={false} axisLine={false} tickMargin={8} minTickGap={25}/>
          <YAxis width={50} tickLine={false} axisLine={false} tickFormatter={fmt}/>
          <Tooltip content={({active,payload}) => active && payload?.length ? <div className="tip">{clock(payload[0].payload.run)}<br/>{fmt(payload[0].payload.actual)} {METRICS[metric][1]} · {label(payload[0].payload.run)}</div> : null}/>
          <Area dataKey="actual" stroke="#83dbc2" strokeWidth={2} fill="url(#fill)" isAnimationActive={false}
            dot={({cx,cy,payload}) => Number.isFinite(cy) ? <circle key={payload.run.id} cx={cx} cy={cy} r={ok(payload.run)?3:4} fill={ok(payload.run)?'#83dbc2':'#ff977f'} stroke="#18201d"/> : <g key={payload.run.id}/>}/>
          <Line dataKey="median" stroke="#a0ada8" strokeDasharray="5 5" dot={false} isAnimationActive={false}/>
        </ComposedChart>
      </ResponsiveContainer>
    </div><div className="axis-caption">Attempt order · oldest to newest</div>
  </section>;
}

function Inspector({run, runs, select}) {
  const parent = runs.find(r => r.id === run.retry_of);
  const retry = runs.find(r => r.retry_of === run.id);
  return <section className="panel inspector">
    <div className="panel-head"><h2>Run inspector</h2><code>#{id(run.id)}</code></div>
    <div className="verdict"><Badge run={run}/><code>exit {run.exit_code ?? '—'}</code></div>
    <table className="metrics"><thead><tr><th>Metric</th><th>Expected¹</th><th>Observed</th></tr></thead>
      <tbody>{Object.entries(METRICS).map(([key,[name,unit]]) => <tr key={key}><td>{name}</td>
        <td>{fmt(run.baseline[key]?.median)}</td><td>{fmt(run[key])} {run[key] != null && unit}</td></tr>)}</tbody></table>
    <small>¹ Median of accepted baseline runs</small>
    {!!run.reasons.length && <ul className="reasons">{run.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
    {run.path && <div className="artifact"><strong>{ok(run)?'Accepted artifact':'Quarantined artifact'}</strong><code>{run.path}</code></div>}
    {run.retry_of && <div className="relation">Retry of {parent ? <button onClick={()=>select(parent.id)}>#{id(parent.id)}</button> : <code>#{id(run.retry_of)}</code>}</div>}
    {retry && <div className="relation">Retry <button onClick={()=>select(retry.id)}>#{id(retry.id)} · {label(retry)} ↗</button></div>}
  </section>;
}

function App() {
  const [requested, setJob] = useState('');
  const {job, jobs, runs, ready, error} = useHistory(requested);
  const [selected, select] = useState(null);
  const [view, setView] = useState('All attempts');
  const bad = runs.filter(r => !ok(r));
  const quarantined = bad.filter(r => r.path);
  const tabs = {'All attempts':runs, 'Failures':bad, 'Quarantine':quarantined};
  const shown = tabs[view];
  const active = runs.find(r => r.id === selected) || bad[0] || runs[0];
  const current = jobs.find(j => j.name === job);
  const selectRun = (value) => {select(value); document.getElementById('inspection')?.scrollIntoView({block:'nearest'});};
  return <>
    <header><div className="bar"><div className="brand"><span className="brand-icon" aria-hidden="true">∿</span>CronGhost</div><span className="bar-divider"/><span className="workspace">Local workspace</span>
      <span className={'live '+(error?'offline':'')} role="status"><i/>{error?'Disconnected':ready?'Live · 3s':'Connecting'}</span></div></header>
    <main><div className="title"><div><h1>Run monitor</h1><p>{ready ? (runs.length ? 'Latest '+runs.length+' attempts · '+date(runs[0]) : 'No recorded attempts') : 'Loading job history…'}</p></div>
      <label>Job<select className="max-w-full truncate" value={job} onChange={e=>{setJob(e.target.value);select(null);}} disabled={!jobs.length}>{jobs.map(j=><option key={j.name}>{j.name}</option>)}</select></label></div>
      {error && <p role="alert" className="alert">{error}. Reconnecting to the local API…</p>}
      {ready && !runs.length && <section className="panel empty"><h2>No attempts yet</h2><p>Run a demo in this workspace to populate the monitor.</p><code>python -m cronghost demo empty-output</code></section>}
      {!!runs.length && <>
        <section className="stats" aria-label="Summary of displayed attempts">{[
          ['Healthy attempts',runs.length-bad.length,'mint'],['Silent failures',bad.filter(r=>r.status==='SILENT_FAILURE').length,'coral'],
          ['Quarantined artifacts',quarantined.length,'amber'],['Successful retries',runs.filter(r=>ok(r)&&r.retry_of).length,'blue'],
        ].map(([name,value,color])=><div key={name}><span className={'indicator '+color}/><span>{name}</span><b>{fmt(value)}</b></div>)}</section>
        <div className="grid" id="inspection"><Fingerprint runs={runs}/><Inspector run={active} runs={runs} select={selectRun}/></div>
        <section className="panel history"><div className="panel-head"><h2>Run timeline</h2><code>Newest first</code></div>
          <div className="tabs" aria-label="Filter attempts">{Object.entries(tabs).map(([name,list])=><button key={name} aria-pressed={view===name} onClick={()=>setView(name)}>{name} <span>{list.length}</span></button>)}</div>
          <div className="scroll"><table><thead><tr>{['Started','Run ID','Outcome','Exit','Output','Duration'].map(t=><th key={t}>{t}</th>)}</tr></thead>
          <tbody>{shown.map(r=><tr key={r.id} className={active?.id===r.id?'selected':''}>
            <td>{clock(r)} <small>{date(r)}</small></td><td><button aria-label={'Inspect run '+r.id} onClick={()=>selectRun(r.id)}>#{id(r.id)}</button></td>
            <td><Badge run={r}/>{current?.current_run===r.id && <small>Published</small>}{r.retry_of && <small>Retry</small>}</td>
            <td>{r.exit_code??'—'}</td><td>{fmt(r.artifact_bytes)}{r.artifact_bytes!=null?' B':''}</td><td>{fmt(r.duration_ms)} ms</td>
          </tr>)}</tbody></table></div>{!shown.length && <p className="no-match">No matching attempts in recent history.</p>}
        </section></>}
    </main></>;
}

createRoot(document.getElementById('root')).render(<App/>);
