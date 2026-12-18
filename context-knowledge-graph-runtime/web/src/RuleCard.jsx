import { useEffect, useState } from 'react';
import { getVersions, oid } from './api';
import { DOMAIN_COLORS, LINK_TYPES } from './graph';

export const day = value => String(value?.$date || value || '').slice(0, 10);
export const openEnded = value => day(value).startsWith('9999');
export const inForce = (version, asOf) =>
  day(version.effStartDate) <= asOf && asOf < day(version.effEndDate);

function Facts({ data }) {
  const entries = Object.entries(data || {}).filter(
    ([key, value]) => key !== 'dataElementsNeeded' && (typeof value !== 'object' || value === null),
  );
  if (!entries.length) return null;
  return (
    <dl className="rule-facts">
      {entries.slice(0, 8).map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function RuleCard({ ruleId, asOf, onClose, onSelect }) {
  const [state, setState] = useState({ loading: true });
  const [showDoc, setShowDoc] = useState(false);
  useEffect(() => {
    let live = true;
    setState({ loading: true });
    setShowDoc(false);
    getVersions(ruleId)
      .then(data => live && setState({ data }))
      .catch(error => live && setState({ error: error.message }));
    return () => {
      live = false;
    };
  }, [ruleId]);

  const data = state.data;
  const current = data?.versions.find(v => inForce(v, asOf)) || data?.versions.at(-1);
  return (
    <aside className="rule-card" aria-label="Rule details">
      <button className="close" onClick={onClose} aria-label="Close rule details">
        ×
      </button>
      {state.loading && <p className="muted">Loading rule…</p>}
      {state.error && <p role="alert">{state.error}</p>}
      {data && (
        <>
          <span className="eyebrow" style={{ color: DOMAIN_COLORS[data.domain] }}>
            {data.domain} rule
          </span>
          <h3>{data.ruleName}</h3>
          <p className="muted">{current?.ruleDataText || current?.description}</p>

          <h4>Versions</h4>
          <ol className="version-timeline">
            {data.versions.map(v => (
              <li key={oid(v._id)} className={v === current ? 'current' : ''}>
                <b>v{v.version}</b>
                <span>
                  {day(v.effStartDate)} → {openEnded(v.effEndDate) ? 'open' : day(v.effEndDate)}
                </span>
                {v === current && <em>in force on {asOf}</em>}
              </li>
            ))}
          </ol>
          <p className="muted small">
            Each version is its own document. Queries pick the one whose dates cover the claim.
          </p>

          <Facts data={current?.ruleData} />

          <h4>Links in this version</h4>
          {current?.relationships?.length ? (
            <ul className="link-list">
              {current.relationships.map(link => (
                <li key={oid(link.targetRuleId) + link.relationship}>
                  <span
                    className="link-type"
                    style={{ color: LINK_TYPES[link.relationship]?.color }}
                  >
                    {LINK_TYPES[link.relationship]?.plain || link.relationship}
                  </span>
                  <button className="link-button" onClick={() => onSelect(oid(link.targetRuleId))}>
                    {link.targetName || oid(link.targetRuleId)}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">No outgoing links.</p>
          )}

          <button className="text-button" onClick={() => setShowDoc(!showDoc)}>
            {showDoc ? 'Hide document' : 'View document'}
          </button>
          {showDoc && <pre className="doc-view">{JSON.stringify(current, null, 2)}</pre>}
        </>
      )}
    </aside>
  );
}
