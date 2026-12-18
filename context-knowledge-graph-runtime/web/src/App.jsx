import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getCatalog, getMap } from './api';
import { CASE_DATES, FOLLOW_DATE, Find, Follow, Reuse, TIME_STOPS, Time } from './chapters';
import { layout, unionMaps } from './graph';
import RuleCard from './RuleCard';
import RuleMap, { MapLegend } from './RuleMap';

const CHAPTERS = [
  {
    id: 'follow',
    n: '①',
    title: 'Follow the links',
    pattern: 'KAG',
    blurb: 'Walk declared rule relationships',
    Panel: Follow,
  },
  {
    id: 'find',
    n: '②',
    title: 'Find a starting point',
    pattern: 'RAG + KAG',
    blurb: 'Search lands anywhere in the graph',
    Panel: Find,
  },
  {
    id: 'time',
    n: '③',
    title: 'Travel in time',
    pattern: 'Versions',
    blurb: 'Same rule, different date, different links',
    Panel: Time,
  },
  {
    id: 'reuse',
    n: '④',
    title: 'Reuse what is known',
    pattern: 'CAG',
    blurb: 'Stored context, fetched by key',
    Panel: Reuse,
  },
];
const PRELOAD = [...new Set([FOLLOW_DATE, ...Object.values(CASE_DATES), ...TIME_STOPS.map(s => s.date)])];

function useMaps() {
  const [maps, setMaps] = useState({});
  const [error, setError] = useState('');
  const requested = useRef(new Set());
  const load = useCallback(dates => {
    dates
      .filter(date => !requested.current.has(date))
      .forEach(date => {
        requested.current.add(date);
        getMap(date)
          .then(map => setMaps(current => ({ ...current, [date]: map })))
          .catch(exc => {
            requested.current.delete(date);
            setError(exc.message);
          });
      });
  }, []);
  useEffect(() => load(PRELOAD), [load]);
  const ready = PRELOAD.every(date => maps[date]);
  const universe = useMemo(() => unionMaps(Object.values(maps)), [maps]);
  const positions = useMemo(() => layout(universe), [universe]);
  const byId = useMemo(() => new Map(universe.nodes.map(n => [n.id, n])), [universe]);
  return { maps, ready, error, load, positions, byId, at: date => maps[date] };
}

export default function App() {
  const [catalog, setCatalog] = useState(null);
  const [catalogError, setCatalogError] = useState('');
  const [chapter, setChapter] = useState('follow');
  const [store, setStoreState] = useState({});
  const [view, setView] = useState({ date: FOLLOW_DATE, highlight: null });
  const [selected, setSelected] = useState(null);
  const maps = useMaps();

  useEffect(() => {
    getCatalog().then(setCatalog).catch(exc => setCatalogError(exc.message));
  }, []);
  useEffect(() => {
    if (view.date) maps.load([view.date]);
  }, [view.date, maps.load]);

  const setStore = useCallback(
    (key, value) =>
      setStoreState(s => ({ ...s, [key]: typeof value === 'function' ? value(s[key]) : value })),
    [],
  );
  const active = CHAPTERS.find(c => c.id === chapter);
  const present = maps.at(view.date);
  const Panel = active.Panel;
  const error = catalogError || maps.error;

  return (
    <div className="studio">
      <header className="topbar">
        <span className="brand">
          <span className="brand-icon">CKG</span>
          <strong>Context Knowledge Graph</strong>
        </span>
        <span className="connection">
          <i className={catalog ? 'online' : ''} />
          {catalog
            ? `Atlas connected · ${catalog.totalRules.toLocaleString()} rule versions`
            : error
              ? 'Atlas unavailable'
              : 'Connecting to Atlas…'}
        </span>
      </header>

      <main>
        <section className="intro">
          <span className="eyebrow">MongoDB · the context layer</span>
          <h1>How an AI agent finds the right rules</h1>
          <p>
            A pharmacy benefit question touches thousands of rules. A context layer gives the agent
            the few that matter, with their connections and the version in force on the claim date.
            Four moves, one database.
          </p>
        </section>

        <nav className="chapters" aria-label="Chapters">
          {CHAPTERS.map(c => (
            <button
              key={c.id}
              className={c.id === chapter ? 'active' : ''}
              aria-pressed={c.id === chapter}
              onClick={() => {
                setChapter(c.id);
                setSelected(null);
              }}
            >
              <span className="num">{c.n}</span>
              <span>
                <b>{c.title}</b>
                <small>{c.blurb}</small>
              </span>
              <span className="pattern">{c.pattern}</span>
            </button>
          ))}
        </nav>

        {error && (
          <p role="alert" className="banner">
            {error}
          </p>
        )}

        <div className="workspace">
          <div className="panel">
            <h2 id={`ch-${chapter}`}>
              <span className="num">{active.n}</span> {active.title}
            </h2>
            <Panel
              key={chapter}
              store={store}
              setStore={setStore}
              setView={setView}
              maps={maps}
              catalog={catalog}
              onSelect={setSelected}
            />
          </div>
          <div className="map-area">
            <div className="map-head">
              <span>
                Rules in force on <b>{view.date}</b>
                {present && ` · ${present.nodes.length} rules · ${present.links.length} links`}
              </span>
              <span className="muted">Click a rule to see its versions and links</span>
            </div>
            {maps.ready && present ? (
              <RuleMap
                positions={maps.positions}
                present={present}
                highlight={view.highlight}
                selectedId={selected}
                onSelect={setSelected}
                fitKey={chapter}
              />
            ) : (
              <div className="rule-map loading">Loading the rule map from Atlas…</div>
            )}
            <MapLegend />
            {selected && (
              <RuleCard
                ruleId={selected}
                asOf={view.date}
                onClose={() => setSelected(null)}
                onSelect={setSelected}
              />
            )}
          </div>
        </div>
      </main>
      <footer>Synthetic pharmacy data · read-only queries against MongoDB Atlas</footer>
    </div>
  );
}
