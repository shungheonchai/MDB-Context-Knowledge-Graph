import { useEffect, useMemo, useRef } from 'react';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { DOMAIN_COLORS, LINK_TYPES, linkKey } from './graph';

function RuleNode({ data }) {
  const color = DOMAIN_COLORS[data.domain] || '#4d6a60';
  const classes = ['rule-node', data.state];
  if (data.entryPoint) classes.push('entry');
  if (data.star) classes.push('seed');
  if (data.isNew) classes.push('is-new');
  if (data.selected) classes.push('selected');
  return (
    <div
      className={classes.join(' ')}
      style={{ '--domain': color }}
      aria-label={`${data.name}, ${data.domain} rule version ${data.version}`}
      data-rule={data.name}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} />
      {data.star && (
        <span className="seed-mark" title="Search started here">
          ★
        </span>
      )}
      <strong>{data.name}</strong>
      <span className="rule-meta">
        <i style={{ background: color }} />
        {data.domain} · v{data.version}
        {data.versions > 1 && <em>{data.versions} versions</em>}
        {data.depth != null && data.state === 'lit' && <b>{data.depth === 0 ? 'start' : `hop ${data.depth}`}</b>}
        {data.isNew && <b className="new-tag">new</b>}
      </span>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  );
}

const nodeTypes = { rule: RuleNode };

function FitOnChange({ fitKey }) {
  const { fitView } = useReactFlow();
  const first = useRef(true);
  useEffect(() => {
    const timer = setTimeout(() => fitView({ padding: 0.08, duration: first.current ? 0 : 400 }), 30);
    first.current = false;
    return () => clearTimeout(timer);
  }, [fitKey, fitView]);
  useEffect(() => {
    let timer;
    const refit = () => {
      clearTimeout(timer);
      timer = setTimeout(() => fitView({ padding: 0.08 }), 150);
    };
    window.addEventListener('resize', refit);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('resize', refit);
    };
  }, [fitView]);
  return null;
}

/**
 * The one map every chapter draws on.
 * - universe/positions: every rule across all dates, so positions never jump.
 * - present: rules and links in force on the chapter's date.
 * - highlight: { lit: Map(ruleId -> hop) | null, seeds, links: Set | null, newIds }
 */
export default function RuleMap({ positions, present, highlight, selectedId, onSelect, fitKey }) {
  const presentIds = useMemo(() => new Set(present.nodes.map(n => n.id)), [present]);
  const lit = highlight?.lit || null;

  const nodes = useMemo(
    () =>
      present.nodes
        .filter(node => positions.has(node.id))
        .map(node => {
          const isLit = lit ? lit.has(node.id) : false;
          return {
            id: node.id,
            type: 'rule',
            position: positions.get(node.id),
            draggable: false,
            connectable: false,
            data: {
              ...node,
              state: lit ? (isLit ? 'lit' : 'dim') : 'idle',
              depth: isLit ? lit.get(node.id) : null,
              star: highlight?.seeds?.has(node.id),
              isNew: highlight?.newIds?.has(node.id),
              selected: node.id === selectedId,
            },
          };
        }),
    [present, positions, lit, highlight, selectedId],
  );

  const edges = useMemo(
    () =>
      present.links
        .filter(link => presentIds.has(link.source) && presentIds.has(link.target))
        .map(link => {
          const style = LINK_TYPES[link.type] || LINK_TYPES.requires;
          const key = linkKey(link.source, link.target);
          const on = lit
            ? lit.has(link.source) &&
              lit.has(link.target) &&
              (!highlight?.links || highlight.links.has(key))
            : null;
          return {
            id: key,
            source: link.source,
            target: link.target,
            className: `rule-link ${on === null ? 'idle' : on ? 'lit' : 'dim'}`,
            label: on && link.type !== 'requires' ? link.type.replace('_', ' ') : undefined,
            labelBgPadding: [4, 2],
            labelStyle: { fill: style.color, fontSize: 10, fontWeight: 600 },
            style: { stroke: style.color, strokeDasharray: style.dash, strokeWidth: on ? 2.4 : 1.3 },
            markerEnd: { type: MarkerType.ArrowClosed, color: style.color, width: 14, height: 14 },
            data: { type: link.type },
          };
        }),
    [present, presentIds, lit, highlight],
  );

  return (
    <div className="rule-map" role="img" aria-label="Rule relationship map">
      <ReactFlowProvider>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodeClick={(_, node) => onSelect(node.id)}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          minZoom={0.2}
          maxZoom={1.6}
          proOptions={{ hideAttribution: true }}
          fitView
        >
          <Background gap={22} color="#e3e8e2" />
          <Controls showInteractive={false} position="bottom-right" />
          <FitOnChange fitKey={fitKey} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}

export function MapLegend() {
  return (
    <div className="map-legend" aria-label="Map legend">
      {Object.entries(LINK_TYPES).map(([type, style]) => (
        <span key={type}>
          <svg width="26" height="8" aria-hidden="true">
            <line x1="0" y1="4" x2="26" y2="4" stroke={style.color} strokeWidth="2" strokeDasharray={style.dash} />
          </svg>
          <b>{type.replace('_', ' ')}</b> {style.plain}
        </span>
      ))}
      <span>
        <span className="legend-ring" /> entry point
      </span>
      <span>
        <span className="legend-star">★</span> search started here
      </span>
    </div>
  );
}
