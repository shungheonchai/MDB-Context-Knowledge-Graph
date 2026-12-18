import { oid } from './api';

export const DOMAIN_COLORS = {
  Pricing: '#185d50',
  Plan: '#445ac7',
  Member: '#a56b19',
  Drug: '#8751a4',
  'Prior auth': '#b75861',
};

export const LINK_TYPES = {
  requires: { color: '#2f6f5e', dash: '', plain: 'needs the result of' },
  supports: { color: '#4b6cc1', dash: '6 4', plain: 'adds evidence for' },
  constrained_by: { color: '#b07a1e', dash: '2 4', plain: 'is limited by' },
  overrides: { color: '#b5475a', dash: '', plain: 'can replace' },
};

export const linkKey = (source, target) => `${source}>${target}`;

/** Merge several map snapshots into one node/link universe (for a stable layout across dates). */
export function unionMaps(maps) {
  const nodes = new Map();
  const links = new Map();
  for (const map of maps) {
    for (const node of map?.nodes || []) if (!nodes.has(node.id)) nodes.set(node.id, node);
    for (const link of map?.links || []) links.set(linkKey(link.source, link.target), link);
  }
  return { nodes: [...nodes.values()], links: [...links.values()] };
}

/**
 * Longest-path layering of a DAG, top to bottom: sources in the top row, every node one row
 * below its deepest parent. Each row is centred and grouped by domain then name.
 */
export function layout(universe, { columnWidth = 250, rowHeight = 96 } = {}) {
  const ids = universe.nodes.map(n => n.id);
  const incoming = new Map(ids.map(id => [id, []]));
  for (const link of universe.links) incoming.get(link.target)?.push(link.source);
  const layer = new Map();
  const visiting = new Set();
  const depthOf = id => {
    if (layer.has(id)) return layer.get(id);
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const parents = incoming.get(id) || [];
    const value = parents.length ? Math.max(...parents.map(depthOf)) + 1 : 0;
    visiting.delete(id);
    layer.set(id, value);
    return value;
  };
  ids.forEach(depthOf);
  const byId = new Map(universe.nodes.map(n => [n.id, n]));
  const columns = new Map();
  for (const id of ids) {
    const column = layer.get(id);
    if (!columns.has(column)) columns.set(column, []);
    columns.get(column).push(byId.get(id));
  }
  const positions = new Map();
  const widest = Math.max(...[...columns.values()].map(members => members.length), 1);
  for (const [level, members] of columns) {
    members.sort((a, b) => a.domain.localeCompare(b.domain) || a.name.localeCompare(b.name));
    const offset = ((widest - members.length) * columnWidth) / 2;
    members.forEach((node, index) =>
      positions.set(node.id, { x: offset + index * columnWidth, y: level * rowHeight }),
    );
  }
  return positions;
}

/** Shortest hop count from any entry point to every reachable node, following link direction. */
export function hopsFromEntries(map) {
  const out = new Map();
  for (const link of map.links) {
    if (!out.has(link.source)) out.set(link.source, []);
    out.get(link.source).push(link.target);
  }
  const hops = new Map();
  const via = new Map();
  const queue = [];
  for (const node of map.nodes) {
    if (node.entryPoint) {
      hops.set(node.id, 0);
      via.set(node.id, node.id);
      queue.push(node.id);
    }
  }
  while (queue.length) {
    const id = queue.shift();
    for (const next of out.get(id) || []) {
      if (!hops.has(next)) {
        hops.set(next, hops.get(id) + 1);
        via.set(next, via.get(id));
        queue.push(next);
      }
    }
  }
  return { hops, via };
}

/** Rules reached by a $graphLookup run: {ruleId -> smallest depth}, plus the seed rule ids. */
export function reachedFromRun(graphStage) {
  const reached = new Map();
  const seeds = [];
  const extra = new Map();
  for (const row of graphStage?.rows || []) {
    const seed = oid(row.ruleId);
    seeds.push(seed);
    for (const item of row.ruleGraph || []) {
      const id = oid(item.ruleId);
      if (!reached.has(id) || item.depth < reached.get(id)) reached.set(id, item.depth);
      extra.set(id, item);
    }
    if (!reached.has(seed)) reached.set(seed, 0);
  }
  return { reached, seeds, docs: extra };
}
