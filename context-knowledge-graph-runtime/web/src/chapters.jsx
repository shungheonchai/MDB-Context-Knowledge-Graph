import { useEffect, useMemo, useRef, useState } from 'react';
import { getContext, getMapPlan, getProfile, getVersions, oid, runRetrieval } from './api';
import { DOMAIN_COLORS, hopsFromEntries, linkKey, reachedFromRun } from './graph';
import { day, inForce } from './RuleCard';

export const FOLLOW_DATE = '2026-10-15';
export const CASE_DATES = { oopm: '2026-10-25', charge25: '2026-09-15' };
const CASE_PROFILES = { oopm: 'terminology_rrf', charge25: 'context_rrf' };
const CASE_LABELS = {
  oopm: 'Why am I still paying coinsurance after reaching my OOPM?',
  charge25: 'Why was I charged $25?',
};
export const TIME_STOPS = [
  { date: '2026-02-15', label: 'Feb 15' },
  { date: '2026-06-01', label: 'Jun 1' },
  { date: '2026-09-15', label: 'Sep 15' },
  { date: '2026-10-15', label: 'Oct 15' },
];
const PROFILE_LABELS = {
  balanced_rrf: 'Balanced',
  terminology_rrf: 'Expand known terms',
  context_rrf: 'Add claim facts',
};

const ms = value => (Number.isFinite(value) ? `${Math.round(value).toLocaleString()} ms` : '—');
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const money = cents =>
  cents == null
    ? '—'
    : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(cents / 100);

function useReveal(maxDepth, key) {
  const [reveal, setReveal] = useState(Infinity);
  useEffect(() => {
    if (maxDepth == null) return undefined;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setReveal(Infinity);
      return undefined;
    }
    setReveal(0);
    let step = 0;
    const timer = setInterval(() => {
      step += 1;
      setReveal(step);
      if (step >= maxDepth) clearInterval(timer);
    }, 420);
    return () => clearInterval(timer);
  }, [maxDepth, key]);
  return reveal;
}

const within = (reached, reveal) =>
  new Map([...reached].filter(([, depth]) => depth <= reveal));

function Copy({ text, label = 'Copy for Compass' }) {
  const [done, setDone] = useState(false);
  return (
    <button
      className="text-button"
      onClick={() => {
        navigator.clipboard?.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1500);
      }}
    >
      {done ? 'Copied' : label}
    </button>
  );
}

function Hood({ children }) {
  return (
    <details className="hood">
      <summary>Under the hood</summary>
      <div className="hood-body">{children}</div>
    </details>
  );
}

const fmtMs = value =>
  value == null ? '—' : value < 1 ? '<1 ms' : `${Number.isInteger(value) ? value : value.toFixed(1)} ms`;

function Waterfall({ profile, appMs, linkedRules }) {
  if (!profile) return <p className="muted small">Measuring each stage…</p>;
  if (profile.error) return <p className="muted small">{profile.error}</p>;
  const longest = Math.max(1, ...profile.rows.map(row => row.ownMs || 0));
  const components = profile.method === 'component explains';
  return (
    <div className="waterfall" aria-label="Stage latency">
      <h4>Time spent in each stage</h4>
      <table>
        <thead>
          <tr>
            <th>Stage</th>
            <th>Docs in → out</th>
            <th>Time</th>
            <th aria-hidden="true" />
          </tr>
        </thead>
        <tbody>
          {profile.rows.map((row, index) => (
            <tr key={index} className={row.ownMs == null ? 'unmeasured' : ''}>
              <td>
                <code>{row.stage}</code>
                {row.indexes.length > 0 && (
                  <small className="index-used">index: {row.indexes.join(', ')}</small>
                )}
                {row.detail && (
                  <small>
                    {row.detail}
                    {row.stage === '$graphLookup' && linkedRules != null
                      ? ` · reaches ${plural(linkedRules, 'rule')}`
                      : ''}
                  </small>
                )}
              </td>
              <td>
                {row.docsIn ?? '·'} → {row.docsOut ?? '·'}
              </td>
              <td>{fmtMs(row.ownMs)}</td>
              <td className="bar-cell">
                <span className="bar" style={{ width: `${((row.ownMs || 0) / longest) * 100}%` }} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="totals">
        {components ? 'Measured stages' : 'Database'}: <b>{fmtMs(profile.serverTotalMs)}</b> · App
        round trip: <b>{fmtMs(appMs)}</b>
      </p>
      <p className="muted small">
        {profile.note} Stage times are the database's own millisecond estimates; the round trip adds
        network and driver time.
      </p>
    </div>
  );
}

function QueryPlan({ plan }) {
  if (!plan) return <p className="muted small">Reading the query plan…</p>;
  if (plan.error) return <p className="muted small">{plan.error}</p>;
  const ok = !plan.collectionScan && !plan.inMemorySort;
  return (
    <div className="query-plan" aria-label="Query plan">
      <h4>How the database ran it</h4>
      <p>
        <span className={`plan-flag ${ok ? 'ok' : 'warn'}`}>
          {plan.collectionScan ? 'collection scan' : plan.inMemorySort ? 'in-memory sort' : 'uses an index'}
        </span>{' '}
        <code>{plan.plan.join(' → ')}</code>
      </p>
      <dl className="plan-facts">
        <div>
          <dt>Index</dt>
          <dd>{plan.indexes.join(', ') || 'none'}</dd>
        </div>
        <div>
          <dt>Keys examined</dt>
          <dd>{plan.keysExamined}</dd>
        </div>
        <div>
          <dt>Documents examined</dt>
          <dd>{plan.docsExamined}</dd>
        </div>
        <div>
          <dt>Returned</dt>
          <dd>{plan.nReturned}</dd>
        </div>
        <div>
          <dt>Database time</dt>
          <dd>{fmtMs(plan.serverMs)}</dd>
        </div>
      </dl>
    </div>
  );
}

function Pipeline({ result }) {
  if (!result) return null;
  return (
    <div className="pipeline">
      <div className="pipeline-head">
        <span>The whole retrieval is one aggregation pipeline</span>
        <Copy text={result.plan.compass} />
      </div>
      <pre className="code-pane">{result.plan.compass}</pre>
    </div>
  );
}

function RunButton({ busy, onClick, children = 'Run it' }) {
  return (
    <button className="run" onClick={onClick} disabled={busy}>
      {busy ? 'Running in Atlas…' : `${children} ↗`}
    </button>
  );
}

function useRunner() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const controller = useRef(null);
  useEffect(() => () => controller.current?.abort(), []);
  const run = async task => {
    controller.current?.abort();
    controller.current = new AbortController();
    setBusy(true);
    setError('');
    try {
      return await task(controller.current.signal);
    } catch (exc) {
      if (exc.name !== 'AbortError') setError(exc.message);
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

/** Run the pipeline once, then fetch its per-stage profile without blocking the result. */
function useProfiledRun(key, setStore) {
  const runner = useRunner();
  const go = async (body, current) => {
    const request = { ...body, execution_mode: 'single', server_timing: false };
    const result = await runner.run(signal => runRetrieval(request, null, signal));
    if (!result) return;
    setStore(key, s => ({ ...(s ?? current), result, timing: null }));
    const settle = timing => setStore(key, s => (s?.result === result ? { ...s, timing } : s));
    getProfile(request)
      .then(settle)
      .catch(exc => settle({ error: exc.message }));
  };
  return { ...runner, go };
}

/* ① KAG: walk declared links from the domain entry points. */
export function Follow({ store, setStore, setView, maps }) {
  const state = store.follow || { depth: 5 };
  const { busy, error, go: execute } = useProfiledRun('follow', setStore);
  const result = state.result;
  const reach = useMemo(() => (result ? reachedFromRun(result.stages.graph) : null), [result]);
  const maxDepth = reach ? Math.max(0, ...reach.reached.values()) : null;
  const reveal = useReveal(maxDepth, result);

  useEffect(() => {
    setView({
      date: FOLLOW_DATE,
      highlight: reach ? { lit: within(reach.reached, reveal), seeds: new Set() } : null,
    });
  }, [reach, reveal, setView]);

  const go = () =>
    execute({
      chapter: 'known',
      case_id: 'charge25',
      question: 'Pricing entry points',
      domain: 'Pricing',
      as_of: FOLLOW_DATE,
      max_depth: state.depth,
    }, state);

  const perHop = reach
    ? [...reach.reached.values()].reduce((acc, d) => ({ ...acc, [d]: (acc[d] || 0) + 1 }), {})
    : {};
  const domains = reach
    ? new Set([...reach.reached.keys()].map(id => maps.byId.get(id)?.domain).filter(Boolean))
    : new Set();
  return (
    <section className="chapter" aria-labelledby="ch-follow">
      <p className="lede">
        Rules don't live alone. Each rule document lists the rules it depends on. MongoDB follows
        those links inside the database, hop by hop, starting from the Pricing entry points.
      </p>
      <span className="op-chip">Follow links · $graphLookup</span>
      <label className="field">
        <span>
          How far to walk: <b>{state.depth} hops</b>
        </span>
        <input
          type="range"
          min="0"
          max="7"
          value={state.depth}
          aria-label="Maximum graph depth"
          onChange={e => setStore('follow', s => ({ ...(s ?? state), depth: Number(e.target.value) }))}
        />
      </label>
      <RunButton busy={busy} onClick={go} />
      {error && <p role="alert">{error}</p>}
      {result && (
        <div className="outcome" data-testid="follow-outcome">
          <p>
            Started at <b>{plural(reach.seeds.length, 'entry point')}</b> and reached{' '}
            <b>{plural(reach.reached.size, 'rule')}</b> across {plural(domains.size, 'domain')} in{' '}
            <b>{ms(result.stages.graph.elapsedMs)}</b>.
          </p>
          <div className="hop-bars">
            {Object.entries(perHop).map(([hop, count]) => (
              <span key={hop}>
                <b>{count}</b>
                {hop === '0' ? 'start' : `hop ${hop}`}
              </span>
            ))}
          </div>
          <p className="muted small">
            Hops measure distance, not importance. Increase the depth and nothing new appears once
            every linked rule is found.
          </p>
        </div>
      )}
      <Hood>
        {result ? (
          <Waterfall
            profile={state.timing}
            appMs={result.stages.graph.elapsedMs}
            linkedRules={reach.reached.size}
          />
        ) : (
          <p className="muted small">Run it to see the time spent in each stage.</p>
        )}
        <Pipeline result={result} />
      </Hood>
    </section>
  );
}

/* ② RAG + KAG: hybrid search picks starting points anywhere in the graph, then walk. */
export function Find({ store, setStore, setView, maps, catalog }) {
  const state = store.find || {
    caseId: 'oopm',
    profile: 'terminology_rrf',
    rerank: true,
    vectorMode: 'exact',
    depth: 5,
  };
  const { busy, error, go: execute } = useProfiledRun('find', setStore);
  const result = state.result;
  const date = CASE_DATES[state.caseId];
  const map = maps.at(date);
  const reach = useMemo(() => (result ? reachedFromRun(result.stages.graph) : null), [result]);
  const maxDepth = reach ? Math.max(0, ...reach.reached.values()) : null;
  const reveal = useReveal(maxDepth, result);
  const entryHops = useMemo(() => (map ? hopsFromEntries(map) : null), [map]);

  useEffect(() => {
    setView({
      date,
      highlight: reach
        ? { lit: within(reach.reached, reveal), seeds: new Set(reach.seeds) }
        : null,
    });
  }, [reach, reveal, date, setView]);

  const update = patch => setStore('find', { ...state, ...patch, result: null, timing: null });
  const go = () =>
    execute({
      chapter: 'discover',
      case_id: state.caseId,
      question: CASE_LABELS[state.caseId],
      profile: state.profile,
      rerank: state.rerank,
      vector_mode: state.vectorMode,
      as_of: date,
      max_depth: state.depth,
    }, state);

  const seeds = result?.stages.graph?.rows || [];
  const describe = seed => {
    const id = oid(seed.ruleId);
    if (seed.entryPoint) return { kind: 'entry', text: 'entry point · top of the graph' };
    const hops = entryHops?.hops.get(id);
    const from = maps.byId.get(entryHops?.via.get(id))?.name;
    if (hops == null) return { kind: 'mid', text: 'not reachable from any entry point' };
    return { kind: 'mid', text: `mid-graph · ${plural(hops, 'hop')} below ${from}` };
  };
  const midSeeds = seeds.filter(seed => !seed.entryPoint);
  const config = result?.plan.queryConfig;
  return (
    <section className="chapter" aria-labelledby="ch-find">
      <p className="lede">
        Real questions don't name a rule. Atlas runs keyword and vector search together, reranks
        the best matches, and uses the top three as starting points, wherever they sit in the
        graph. Then it follows their links.
      </p>
      <span className="op-chip">Search · $rankFusion → $rerank → $graphLookup</span>
      <fieldset className="questions">
        <legend>Member question</legend>
        {(catalog?.cases || []).map(c => (
          <label key={c.id} className={state.caseId === c.id ? 'chosen' : ''}>
            <input
              type="radio"
              name="case"
              value={c.id}
              checked={state.caseId === c.id}
              onChange={() => update({ caseId: c.id, profile: CASE_PROFILES[c.id] })}
            />
            “{CASE_LABELS[c.id] || c.question}”
          </label>
        ))}
      </fieldset>
      <RunButton busy={busy} onClick={go} />
      {error && <p role="alert">{error}</p>}
      {result && (
        <div className="outcome" data-testid="find-outcome">
          <p>
            Hybrid search fused keyword and vector matches into the top 20
            {state.rerank ? ', Voyage reranked the first 10,' : ''} and kept{' '}
            <b>{plural(seeds.length, 'starting point')}</b>:
          </p>
          <ol className="seed-list">
            {seeds.map((seed, index) => {
              const info = describe(seed);
              return (
                <li key={oid(seed._id)} className={info.kind}>
                  <span className="seed-star">★</span>
                  <span>
                    <b>{seed.ruleName}</b>
                    <small style={{ color: DOMAIN_COLORS[seed.ruleDomain] }}>
                      {seed.ruleDomain} · {info.text}
                    </small>
                    {seed.hybridRank != null && (
                      <small className="rank-move">
                        hybrid #{seed.hybridRank}
                        {state.rerank ? ` → reranked #${index + 1}` : ''}
                      </small>
                    )}
                  </span>
                </li>
              );
            })}
          </ol>
          {midSeeds.length > 0 && (
            <p className="insight">
              <b>{midSeeds[0].ruleName}</b> is not an entry point. A walk from the top only reaches
              it through {maps.byId.get(entryHops?.via.get(oid(midSeeds[0].ruleId)))?.name || 'other rules'}.
              Search dropped straight into the middle of the graph because its wording matched the
              question.
            </p>
          )}
          <p>
            From those starting points: <b>{plural(reach.reached.size, 'rule')}</b> in{' '}
            <b>{ms(result.stages.graph.elapsedMs)}</b> end to end.
          </p>
          <p className="muted small">
            These are candidate rules and evidence, not proof that a rule was applied.
          </p>
        </div>
      )}
      <Hood>
        <div className="hood-controls">
          <label>
            Search profile
            <select
              aria-label="Retrieval profile"
              value={state.profile}
              onChange={e => update({ profile: e.target.value })}
            >
              {(catalog?.profiles || []).map(p => (
                <option key={p} value={p}>
                  {PROFILE_LABELS[p] || p}
                </option>
              ))}
            </select>
          </label>
          <label>
            Vector search
            <select
              aria-label="Vector search mode"
              value={state.vectorMode}
              onChange={e => update({ vectorMode: e.target.value })}
            >
              <option value="exact">Exact (baseline)</option>
              <option value="ann">Approximate (ANN)</option>
            </select>
          </label>
          <label>
            Walk depth
            <select
              aria-label="Maximum graph depth"
              value={state.depth}
              onChange={e => update({ depth: Number(e.target.value) })}
            >
              {[0, 1, 2, 3, 4, 5, 6, 7].map(d => (
                <option key={d} value={d}>
                  {d} hops
                </option>
              ))}
            </select>
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={state.rerank}
              onChange={e => update({ rerank: e.target.checked })}
            />
            Rerank with Voyage
          </label>
        </div>
        {config && (
          <div className="query-context">
            <h4>What was searched</h4>
            <p>
              <code>{config.retrievalText}</code>
            </p>
            {config.equivalentExpansions?.length > 0 && (
              <p>Same meaning: {config.equivalentExpansions.join(', ')}</p>
            )}
            {config.relatedConcepts?.length > 0 && (
              <p>Related concepts: {config.relatedConcepts.join(', ')}</p>
            )}
            {config.claimContext && <p>Claim facts: {config.claimContext}</p>}
          </div>
        )}
        {result ? (
          <Waterfall
            profile={state.timing}
            appMs={result.stages.graph.elapsedMs}
            linkedRules={reach.reached.size}
          />
        ) : (
          <p className="muted small">Run it to see the time spent in each stage.</p>
        )}
        <Pipeline result={result} />
      </Hood>
    </section>
  );
}

function VersionStrip({ ruleId, date, valueOf, title, onShow }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    getVersions(ruleId).then(setData).catch(() => setData(null));
  }, [ruleId]);
  if (!data) return null;
  const firstStart = day(data.versions[0].effStartDate);
  return (
    <div className="version-strip" aria-label={`${title} versions`}>
      <div className="strip-head">
        <b>{title}</b>
        {onShow && (
          <button className="text-button" onClick={() => onShow(ruleId)}>
            Open
          </button>
        )}
      </div>
      <ol>
        {date < firstStart && (
          <li className="current">
            <b>—</b>
            <span>not yet in force</span>
          </li>
        )}
        {data.versions.map(v => (
          <li key={oid(v._id)} className={inForce(v, date) ? 'current' : ''}>
            <b>v{v.version}</b>
            <span>from {day(v.effStartDate)}</span>
            <em>{valueOf(v)}</em>
          </li>
        ))}
      </ol>
    </div>
  );
}

/* ③ Versions: the same query on a different date sees different rules and different links. */
export function Time({ store, setStore, setView, maps, catalog, onSelect }) {
  const state = store.time || { stop: TIME_STOPS.length - 1 };
  const stop = TIME_STOPS[state.stop];
  const previous = TIME_STOPS[state.stop - 1];
  const map = maps.at(stop.date);
  const before = previous ? maps.at(previous.date) : null;
  const newIds = useMemo(() => {
    if (!map || !before) return new Set();
    const old = new Set(before.nodes.map(n => n.id));
    return new Set(map.nodes.filter(n => !old.has(n.id)).map(n => n.id));
  }, [map, before]);

  useEffect(() => {
    setView({ date: stop.date, highlight: { lit: null, newIds } });
  }, [stop.date, newIds, setView]);

  const [mapPlan, setMapPlan] = useState(null);
  useEffect(() => {
    let live = true;
    setMapPlan(null);
    getMapPlan(stop.date)
      .then(plan => live && setMapPlan(plan))
      .catch(exc => live && setMapPlan({ error: exc.message }));
    return () => {
      live = false;
    };
  }, [stop.date]);

  const featured = catalog?.featuredRules || {};
  const query = `db.rulesSets.find(${mapPlan?.filter || '…'})`;
  return (
    <section className="chapter" aria-labelledby="ch-time">
      <p className="lede">
        Rules change. Each change is a new version of the document with its own dates, and its own
        links. Pick a date and the map shows only what was in force that day.
      </p>
      <span className="op-chip">Versioned documents · date filter on every hop</span>
      <label className="field">
        <span>
          Claim date: <b>{stop.date}</b>
        </span>
        <input
          type="range"
          min="0"
          max={TIME_STOPS.length - 1}
          value={state.stop}
          aria-label="Claim date"
          list="time-stops"
          onChange={e => setStore('time', { stop: Number(e.target.value) })}
        />
        <datalist id="time-stops">
          {TIME_STOPS.map((s, i) => (
            <option key={s.date} value={i} label={s.label} />
          ))}
        </datalist>
        <span className="stops">
          {TIME_STOPS.map(s => (
            <small key={s.date}>{s.label}</small>
          ))}
        </span>
      </label>
      {map && (
        <div className="outcome" data-testid="time-outcome">
          <p>
            In force on {stop.label}: <b>{plural(map.nodes.length, 'rule')}</b>,{' '}
            <b>{plural(map.links.length, 'link')}</b>.
          </p>
          {before && (
            <p className="muted">
              {newIds.size
                ? `${plural(newIds.size, 'rule')} took effect since ${previous.label} (marked “new”).`
                : `No rules added since ${previous.label}.`}{' '}
              Change: {map.links.length - before.links.length >= 0 ? '+' : ''}
              {map.links.length - before.links.length} links.
            </p>
          )}
        </div>
      )}
      {featured.feeCap && (
        <VersionStrip
          ruleId={featured.feeCap}
          date={stop.date}
          title="Specialty dispensing fee cap"
          valueOf={v => money((v.ruleData?.maxDispensingFee ?? 0) * 100)}
        />
      )}
      {featured.mac && (
        <VersionStrip
          ruleId={featured.mac}
          date={stop.date}
          title="MAC price limit"
          valueOf={v => plural(v.relationships?.length || 0, 'link')}
          onShow={onSelect}
        />
      )}
      <p className="muted small">
        Same rule id, different versions. Nothing is overwritten, so a claim from any date can be
        explained with the rules that applied on that date.
      </p>
      <Hood>
        <p>The map query for this date:</p>
        <pre className="code-pane">{query}</pre>
        <QueryPlan plan={mapPlan} />
        <p className="muted small">
          The same date filter sits inside <code>$graphLookup</code> as{' '}
          <code>restrictSearchWithMatch</code>, so a walk never crosses into a version that was not
          in force. App round trip for the map: {ms(map?.elapsedMs)}.
        </p>
      </Hood>
    </section>
  );
}

/* ④ CAG: a known claim's context is fetched by key. No search, no traversal. */
export function Reuse({ store, setStore, setView, catalog }) {
  const state = store.reuse || { claimId: 'gen-rule-claim-tier-3-brand' };
  const { busy, error, run } = useRunner();
  const result = state.result;
  const date = day(result?.claim?.serviceDate) || FOLLOW_DATE;
  const findTime = store.find?.result?.stages.graph?.elapsedMs;

  const highlight = useMemo(() => {
    if (!result) return null;
    if (!result.hit) return { lit: new Map() };
    const ctx = result.context;
    return {
      lit: new Map(ctx.nodes.map(n => [n.ruleId, null])),
      seeds: new Set(ctx.entryRuleIds),
      links: new Set(ctx.edges.map(e => linkKey(e.sourceRuleId, e.targetRuleId))),
    };
  }, [result]);
  useEffect(() => {
    setView({ date, highlight });
  }, [date, highlight, setView]);

  const go = () =>
    run(async () => {
      const data = await getContext(state.claimId);
      setStore('reuse', { ...state, result: data });
    });
  const claims = catalog?.contextClaims || [];
  return (
    <section className="chapter" aria-labelledby="ch-reuse">
      <p className="lede">
        Once an agent has worked out which rules a claim needs, it can store that context. The next
        question about the same claim is a lookup by key: no search, no walk. On a miss, fall back
        to ② Find.
      </p>
      <span className="op-chip">Exact-key lookup · findOne</span>
      <label className="field">
        <span>Claim</span>
        <select
          aria-label="Claim to look up"
          value={state.claimId}
          onChange={e => setStore('reuse', { claimId: e.target.value })}
        >
          <optgroup label="Context stored">
            {claims
              .filter(c => c.status)
              .map(c => (
                <option key={c.claimId} value={c.claimId}>
                  {c.claimId} ({c.status})
                </option>
              ))}
          </optgroup>
          <optgroup label="Nothing stored yet">
            {claims
              .filter(c => !c.status)
              .map(c => (
                <option key={c.claimId} value={c.claimId}>
                  {c.claimId}
                </option>
              ))}
          </optgroup>
        </select>
      </label>
      <RunButton busy={busy} onClick={go}>
        Look it up
      </RunButton>
      {error && <p role="alert">{error}</p>}
      {result && result.hit && (
        <div className="outcome hit" data-testid="reuse-outcome">
          <p>
            <b>Found</b> in <b>{ms(result.elapsedMs)}</b> with one key lookup:{' '}
            {plural(result.context.nodes.length, 'rule')},{' '}
            {plural(result.context.edges.length, 'link')}, status{' '}
            <b>{result.context.status}</b>.
          </p>
          {findTime != null && (
            <p className="compare">
              ② Search + rerank + walk took <b>{ms(findTime)}</b>. The lookup took{' '}
              <b>{ms(result.elapsedMs)}</b>.
            </p>
          )}
          {findTime == null && <p className="muted small">Run ② Find to compare the timing.</p>}
          {result.context.blockers?.length > 0 && (
            <p className="muted">Blocked by: {result.context.blockers.join(', ')}</p>
          )}
        </div>
      )}
      {result && !result.hit && (
        <div className="outcome miss" data-testid="reuse-outcome">
          <p>
            <b>Nothing stored</b> for {result.claimId}. An agent would run ② Find, check the
            evidence, then store the result so the next lookup is a hit.
          </p>
        </div>
      )}
      <Hood>
        <pre className="code-pane">{result?.query || 'db.rule_strategies.findOne({ claimRef: … })'}</pre>
        {result && <QueryPlan plan={result.plan || { error: 'Query plan unavailable.' }} />}
        <p className="muted small">
          “CAG” here means context-augmented generation: reuse context that is already assembled.
          It is not a model's KV cache.
        </p>
      </Hood>
    </section>
  );
}
