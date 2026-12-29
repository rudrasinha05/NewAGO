'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { Badge, Button, ExecutionStateBadge } from '@ago/ui';
import { Box, Eye, Layers, RotateCcw, ShieldAlert } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';
import type { OrgNode, OrgNodeTier } from '@/lib/types';

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface PositionedNode {
  node: OrgNode;
  pos: Vec3;
  color: string;
  isPersistedActive: boolean;
  isInActiveChain: boolean;
  unreadCount: number;
}

interface BrainEdge {
  key: string;
  fromId: string;
  toId: string;
  kind: 'reporting' | 'task';
  isActiveRed: boolean;
}

const TIER_Y: Record<OrgNodeTier, number> = {
  founder: 4.8,
  ceo: 2.9,
  board_seat: 2.9,
  dept_head: 0.9,
  manager: -1.1,
  employee: -3.0,
  project: -4.9,
};

function computeLayout(nodes: OrgNode[]): PositionedNode[] {
  const activeRunReceipts = nodes
    .map((n) => n.persistedRun)
    .filter((r): r is NonNullable<typeof r> => r !== null && r.status === 'running');

  const activeChainIds = new Set<string>();
  const activeOwnerIds = new Set<string>();
  for (const r of activeRunReceipts) {
    for (const cid of r.involvedChainNodeIds) activeChainIds.add(cid);
  }
  for (const n of nodes) {
    if (n.persistedRun?.status === 'running') activeOwnerIds.add(n.id);
  }

  const byTier = new Map<OrgNodeTier, OrgNode[]>();
  for (const node of nodes) {
    const arr = byTier.get(node.tier) ?? [];
    arr.push(node);
    byTier.set(node.tier, arr);
  }

  const placed: PositionedNode[] = [];
  const addRow = (tier: OrgNodeTier, spacingX: number, zBase: number, xOffset = 0) => {
    const list = byTier.get(tier) ?? [];
    const total = list.length;
    list.forEach((node, idx) => {
      const centerOffset = total > 1 ? idx - (total - 1) / 2 : 0;
      const x = xOffset + centerOffset * spacingX;
      const z = zBase + (idx % 2 === 0 ? 0.35 : -0.35);
      const isPersistedActive = activeOwnerIds.has(node.id);
      const isInActiveChain = activeChainIds.has(node.id) || isPersistedActive;
      const color = isPersistedActive
        ? '#ef4444'
        : node.executionState === 'waiting'
        ? '#5b9bf8'
        : node.executionState === 'blocked'
        ? '#fbbf24'
        : node.executionState === 'failed'
        ? '#f87171'
        : node.executionState === 'proposed'
        ? '#38bdf8'
        : '#64748b';

      placed.push({
        node,
        pos: { x, y: TIER_Y[tier], z },
        color,
        isPersistedActive,
        isInActiveChain,
        unreadCount: Math.max(0, node.lifetimeEventCount - node.lastReadEventSeq),
      });
    });
  };

  addRow('founder', 2.4, 0);
  addRow('ceo', 2.2, 0.4);
  addRow('board_seat', 1.85, -3.2);
  addRow('dept_head', 2.75, 0.25);
  addRow('manager', 2.6, 0.55);
  addRow('employee', 2.2, 0.8);
  addRow('project', 3.1, 0.3);

  return placed;
}

function computeEdges(nodes: OrgNode[]): BrainEdge[] {
  const activeChains = nodes
    .filter((n) => n.persistedRun?.status === 'running')
    .map((n) => new Set(n.persistedRun?.involvedChainNodeIds ?? []));

  const inSameActiveChain = (a: string, b: string) =>
    activeChains.some((chain) => chain.has(a) && chain.has(b));

  const nodeIds = new Set(nodes.map((n) => n.id));
  const edges: BrainEdge[] = [];

  for (const node of nodes) {
    if (node.reportsToId && nodeIds.has(node.reportsToId)) {
      edges.push({
        key: `rep:${node.reportsToId}->${node.id}`,
        fromId: node.reportsToId,
        toId: node.id,
        kind: 'reporting',
        isActiveRed: inSameActiveChain(node.reportsToId, node.id),
      });
    }
    if (node.tier === 'employee' && node.activeProjectId) {
      const projNode = nodes.find(
        (n) =>
          n.tier === 'project' &&
          (n.activeProjectId === node.activeProjectId ||
            n.id === `node-${node.activeProjectId}`)
      );
      if (projNode) {
        edges.push({
          key: `task:${node.id}->${projNode.id}`,
          fromId: node.id,
          toId: projNode.id,
          kind: 'task',
          isActiveRed:
            node.persistedRun?.status === 'running' &&
            projNode.persistedRun?.status === 'running',
        });
      }
    }
  }

  return edges;
}

function detectWebGLAvailable(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    const canvas = document.createElement('canvas');
    const gl =
      canvas.getContext('webgl2') ||
      canvas.getContext('webgl') ||
      canvas.getContext('experimental-webgl');
    return Boolean(gl);
  } catch {
    return false;
  }
}

function makeLabelSprite(text: string, subText: string | null, isDark: boolean, isRed: boolean): THREE.Sprite {
  const canvas = document.createElement('canvas');
  canvas.width = 360;
  canvas.height = subText ? 96 : 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = isDark ? 'rgba(21, 25, 33, 0.9)' : 'rgba(255, 255, 255, 0.94)';
    ctx.strokeStyle = isRed ? '#ef4444' : isDark ? '#3c475c' : '#9aa8bc';
    ctx.lineWidth = isRed ? 4 : 2;

    const r = 10;
    const w = canvas.width - 8;
    const h = canvas.height - 8;
    ctx.beginPath();
    ctx.roundRect(4, 4, w, h, r);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = isDark ? '#f1f5f9' : '#0f172a';
    ctx.font = 'bold 24px Inter, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, canvas.width / 2, subText ? 34 : 32);

    if (subText) {
      ctx.fillStyle = isRed ? '#f87171' : isDark ? '#93c5fd' : '#1d4ed8';
      ctx.font = '600 18px Inter, system-ui, sans-serif';
      ctx.fillText(subText, canvas.width / 2, 68);
    }
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.needsUpdate = true;
  const material = new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false });
  const sprite = new THREE.Sprite(material);
  sprite.scale.set(2.3, subText ? 0.62 : 0.42, 1);
  return sprite;
}

/**
 * Interactive 3D Company Brain (Three.js/WebGL) with automatic 2D Canvas fallback (VIS-008).
 * - Strict VIS-002 / VIS-003: Red border/halo & illuminated red links ONLY for persisted running tasks.
 * - Shows active project title on worker nodes.
 * - Durable counted event popups per employee (lifetime vs unread).
 */
export function CompanyBrain3D() {
  const { state, theme, openEmployeeEventModal } = useAgoStore();
  const isDark = theme === 'dark';

  const [renderMode, setRenderMode] = useState<'3d' | '2d'>('3d');
  const [webglFallbackReason, setWebglFallbackReason] = useState<string | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string>('');
  const [orbit, setOrbit] = useState({ yaw: 0.2, pitch: 0.14, zoom: 1.0 });

  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvas2dRef = useRef<HTMLCanvasElement | null>(null);
  const dragRef = useRef<{ active: boolean; x: number; y: number; moved: boolean }>({
    active: false,
    x: 0,
    y: 0,
    moved: false,
  });

  const positioned = useMemo(() => computeLayout(state.nodes), [state.nodes]);
  const edges = useMemo(() => computeEdges(state.nodes), [state.nodes]);
  const nodeMap = useMemo(() => new Map(positioned.map((p) => [p.node.id, p])), [positioned]);

  const activeRunningCount = useMemo(
    () => state.persistedTasks.filter((t) => t.status === 'running').length,
    [state.persistedTasks]
  );

  const activeRedLinksCount = useMemo(
    () => edges.filter((e) => e.isActiveRed).length,
    [edges]
  );

  // Detect WebGL capability on mount (automatic fallback per VIS-008)
  useEffect(() => {
    if (!detectWebGLAvailable()) {
      setRenderMode('2d');
      setWebglFallbackReason('WebGL unavailable in this browser/GPU context — auto-switched to 2D Canvas fallback (VIS-008).');
    }
  }, []);

  // Three.js WebGL interactive scene
  useEffect(() => {
    if (renderMode !== '3d' || !containerRef.current) return;
    const container = containerRef.current;
    const width = Math.max(320, container.clientWidth);
    const height = 460;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setRenderMode('2d');
      setWebglFallbackReason('WebGL context initialization failed — active 2D Canvas fallback (VIS-008).');
      return;
    }

    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    container.innerHTML = '';
    container.appendChild(renderer.domElement);
    renderer.domElement.setAttribute('aria-label', 'Interactive 3D Company Brain hierarchy canvas');

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(isDark ? '#0b0e14' : '#eef2f6');

    const camera = new THREE.PerspectiveCamera(46, width / height, 0.1, 100);
    const updateCamera = (yaw: number, pitch: number, zoom: number) => {
      const dist = 16.5 / zoom;
      camera.position.set(
        Math.sin(yaw) * Math.cos(pitch) * dist,
        Math.sin(pitch) * dist + 0.4,
        Math.cos(yaw) * Math.cos(pitch) * dist
      );
      camera.lookAt(0, -0.1, 0);
    };
    updateCamera(orbit.yaw, orbit.pitch, orbit.zoom);

    scene.add(new THREE.AmbientLight(0xffffff, isDark ? 0.72 : 0.9));
    const dirLight = new THREE.DirectionalLight(0xffffff, 0.85);
    dirLight.position.set(8, 12, 10);
    scene.add(dirLight);

    // Subtle tier rings for spatial readability
    const tierRingMat = new THREE.LineBasicMaterial({
      color: isDark ? 0x263042 : 0xcbd5e1,
      transparent: true,
      opacity: 0.45,
    });
    for (const y of [4.8, 2.9, 0.9, -1.1, -3.0, -4.9]) {
      const pts: THREE.Vector3[] = [];
      for (let i = 0; i <= 48; i++) {
        const a = (i / 48) * Math.PI * 2;
        pts.push(new THREE.Vector3(Math.cos(a) * 7.8, y, Math.sin(a) * 3.8));
      }
      scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), tierRingMat));
    }

    // Reporting & task links
    const pulsingLines: THREE.LineBasicMaterial[] = [];
    for (const edge of edges) {
      const a = nodeMap.get(edge.fromId);
      const b = nodeMap.get(edge.toId);
      if (!a || !b) continue;
      const points = [
        new THREE.Vector3(a.pos.x, a.pos.y, a.pos.z),
        new THREE.Vector3(b.pos.x, b.pos.y, b.pos.z),
      ];
      const mat = new THREE.LineBasicMaterial({
        color: edge.isActiveRed ? 0xef4444 : isDark ? 0x475569 : 0x94a3b8,
        transparent: true,
        opacity: edge.isActiveRed ? 0.98 : 0.45,
      });
      if (edge.isActiveRed) pulsingLines.push(mat);
      scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), mat));
    }

    // Nodes + active red halos + labels
    const clickableMeshes: THREE.Mesh[] = [];
    const ringHalos: THREE.Mesh[] = [];
    for (const p of positioned) {
      const radius =
        p.node.tier === 'founder' || p.node.tier === 'ceo'
          ? 0.5
          : p.node.tier === 'dept_head' || p.node.tier === 'project'
          ? 0.42
          : 0.36;

      const geo =
        p.node.tier === 'project'
          ? new THREE.BoxGeometry(radius * 1.8, radius * 1.15, radius * 1.4)
          : new THREE.SphereGeometry(radius, 22, 18);

      const mat = new THREE.MeshStandardMaterial({
        color: p.color,
        emissive: p.isPersistedActive ? 0xdc2626 : p.isInActiveChain ? 0x7f1d1d : 0x000000,
        emissiveIntensity: p.isPersistedActive ? 0.65 : p.isInActiveChain ? 0.3 : 0,
        roughness: 0.35,
        metalness: 0.2,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(p.pos.x, p.pos.y, p.pos.z);
      mesh.userData = { nodeId: p.node.id };
      scene.add(mesh);
      clickableMeshes.push(mesh);

      if (p.isPersistedActive || p.node.id === selectedNodeId) {
        const ringGeo = new THREE.RingGeometry(radius + 0.12, radius + 0.22, 32);
        const ringMat = new THREE.MeshBasicMaterial({
          color: p.isPersistedActive ? 0xef4444 : 0x60a5fa,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.9,
        });
        const ring = new THREE.Mesh(ringGeo, ringMat);
        ring.position.copy(mesh.position);
        scene.add(ring);
        ringHalos.push(ring);
      }

      const subLabel =
        p.node.activeProjectTitle && (p.node.tier === 'employee' || p.node.tier === 'manager')
          ? p.node.activeProjectTitle
          : p.unreadCount > 0
          ? `${p.node.lifetimeEventCount} evt (${p.unreadCount} new)`
          : null;

      const sprite = makeLabelSprite(p.node.codeName, subLabel, isDark, p.isPersistedActive);
      sprite.position.set(p.pos.x, p.pos.y + radius + 0.42, p.pos.z);
      scene.add(sprite);
    }

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();

    const handleClick = (ev: MouseEvent) => {
      if (dragRef.current.moved) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(clickableMeshes, false);
      if (hits.length > 0) {
        const hitId = hits[0]?.object.userData?.nodeId as string | undefined;
        if (hitId) {
          setSelectedNodeId(hitId);
          openEmployeeEventModal(hitId);
        }
      }
    };

    renderer.domElement.addEventListener('click', handleClick);

    const handleResize = () => {
      const nextW = Math.max(320, container.clientWidth);
      camera.aspect = nextW / height;
      camera.updateProjectionMatrix();
      renderer.setSize(nextW, height);
    };
    window.addEventListener('resize', handleResize);

    let rafId = 0;
    const clock = new THREE.Clock();
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      const t = clock.getElapsedTime();
      for (const ring of ringHalos) {
        ring.lookAt(camera.position);
      }
      for (const mat of pulsingLines) {
        mat.opacity = 0.72 + Math.sin(t * 4.0) * 0.25;
      }
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', handleResize);
      renderer.domElement.removeEventListener('click', handleClick);
      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh || obj instanceof THREE.Line) {
          obj.geometry.dispose();
          if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose());
          else obj.material.dispose();
        }
      });
      renderer.dispose();
      container.innerHTML = '';
    };
  }, [renderMode, positioned, edges, nodeMap, isDark, selectedNodeId, orbit, openEmployeeEventModal]);

  // 2D Canvas Fallback Renderer (VIS-008)
  const draw2DFallback = useCallback(() => {
    const canvas = canvas2dRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = isDark ? '#0b0e14' : '#eef2f6';
    ctx.fillRect(0, 0, w, h);

    const project = (p: Vec3) => {
      const x = w / 2 + (p.x * Math.cos(orbit.yaw) - p.z * Math.sin(orbit.yaw)) * 52 * orbit.zoom;
      const y = h / 2 - p.y * 37 * orbit.zoom;
      return { x, y };
    };

    // Edges
    for (const edge of edges) {
      const a = nodeMap.get(edge.fromId);
      const b = nodeMap.get(edge.toId);
      if (!a || !b) continue;
      const pa = project(a.pos);
      const pb = project(b.pos);
      ctx.beginPath();
      ctx.moveTo(pa.x, pa.y);
      ctx.lineTo(pb.x, pb.y);
      ctx.strokeStyle = edge.isActiveRed
        ? '#ef4444'
        : isDark
        ? 'rgba(100,116,139,0.55)'
        : 'rgba(100,116,139,0.65)';
      ctx.lineWidth = edge.isActiveRed ? 3 : 1.3;
      ctx.stroke();
    }

    // Nodes
    for (const p of positioned) {
      const pt = project(p.pos);
      const isSel = p.node.id === selectedNodeId;
      const boxW = 108;
      const boxH = p.node.activeProjectTitle ? 42 : 30;

      ctx.fillStyle = isDark ? '#151921' : '#ffffff';
      ctx.strokeStyle = p.isPersistedActive
        ? '#ef4444'
        : isSel
        ? '#5b9bf8'
        : isDark
        ? '#3c475c'
        : '#9aa8bc';
      ctx.lineWidth = p.isPersistedActive || isSel ? 2.6 : 1.2;

      ctx.beginPath();
      ctx.roundRect(pt.x - boxW / 2, pt.y - boxH / 2, boxW, boxH, 6);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = isDark ? '#f1f5f9' : '#0f172a';
      ctx.font = 'bold 11px Inter, system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(p.node.codeName, pt.x, pt.y - (p.node.activeProjectTitle ? 4 : -4));

      if (p.node.activeProjectTitle) {
        ctx.fillStyle = p.isPersistedActive ? '#ef4444' : isDark ? '#93c5fd' : '#1d4ed8';
        ctx.font = '600 9.5px Inter, system-ui, sans-serif';
        ctx.fillText(p.node.activeProjectTitle, pt.x, pt.y + 12);
      }
    }
  }, [edges, isDark, nodeMap, orbit, positioned, selectedNodeId]);

  useEffect(() => {
    if (renderMode === '2d') draw2DFallback();
  }, [renderMode, draw2DFallback]);

  const handle2DClick = (ev: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvas2dRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / rect.width;
    const scaleY = canvas.height / rect.height;
    const mx = (ev.clientX - rect.left) * scaleX;
    const my = (ev.clientY - rect.top) * scaleY;

    for (const p of positioned) {
      const px =
        canvas.width / 2 +
        (p.pos.x * Math.cos(orbit.yaw) - p.pos.z * Math.sin(orbit.yaw)) * 52 * orbit.zoom;
      const py = canvas.height / 2 - p.pos.y * 37 * orbit.zoom;
      if (Math.abs(mx - px) <= 56 && Math.abs(my - py) <= 22) {
        setSelectedNodeId(p.node.id);
        openEmployeeEventModal(p.node.id);
        return;
      }
    }
  };

  const selectedNode = state.nodes.find((n) => n.id === selectedNodeId) ?? state.nodes[0];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={activeRunningCount > 0 ? 'danger' : 'neutral'}>
            <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
            Persisted Running Nodes: {activeRunningCount}
          </Badge>
          <Badge tone={activeRedLinksCount > 0 ? 'danger' : 'neutral'}>
            Red Active Links: {activeRedLinksCount}
          </Badge>
          <Badge tone="info">
            {renderMode === '3d' ? 'Three.js WebGL 3D' : '2D Canvas Fallback (VIS-008)'}
          </Badge>
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant={renderMode === '3d' ? 'primary' : 'secondary'}
            leftIcon={<Box className="h-3.5 w-3.5" />}
            onClick={() => setRenderMode('3d')}
          >
            3D WebGL
          </Button>
          <Button
            size="sm"
            variant={renderMode === '2d' ? 'primary' : 'secondary'}
            leftIcon={<Layers className="h-3.5 w-3.5" />}
            onClick={() => setRenderMode('2d')}
          >
            2D Fallback
          </Button>
          <Button
            size="sm"
            variant="ghost"
            leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
            onClick={() => setOrbit({ yaw: 0.2, pitch: 0.14, zoom: 1.0 })}
          >
            Reset View
          </Button>
        </div>
      </div>

      {webglFallbackReason && renderMode === '2d' && (
        <p className="rounded border px-3 py-2 text-xs" style={{ borderColor: 'var(--ago-warning)', backgroundColor: 'var(--ago-warning-soft)' }}>
          {webglFallbackReason}
        </p>
      )}

      {state.nodes.length === 0 ? (
        <div
          data-testid="brain-empty-state"
          className="flex h-[240px] flex-col items-center justify-center rounded-lg border p-6 text-center text-xs"
          style={{
            borderColor: 'var(--ago-border)',
            backgroundColor: isDark ? '#0b0e14' : '#eef2f6',
            color: 'var(--ago-muted)',
          }}
        >
          <p className="font-semibold" style={{ color: 'var(--ago-ink)' }}>
            No hierarchy nodes yet
          </p>
          <p className="mt-1">
            {state.backendOnline
              ? 'Bootstrap organization hierarchy or add employees to render the 3D Company Brain.'
              : 'Backend offline — connect the live FastAPI server to load organization nodes.'}
          </p>
        </div>
      ) : (
        <div
          className="relative overflow-hidden rounded-lg border"
          style={{
            borderColor: activeRunningCount > 0 ? 'var(--ago-running)' : 'var(--ago-border)',
            backgroundColor: isDark ? '#0b0e14' : '#eef2f6',
          }}
          onPointerDown={(e) => {
            dragRef.current = { active: true, x: e.clientX, y: e.clientY, moved: false };
          }}
          onPointerMove={(e) => {
            if (!dragRef.current.active) return;
            const dx = e.clientX - dragRef.current.x;
            const dy = e.clientY - dragRef.current.y;
            if (Math.abs(dx) > 3 || Math.abs(dy) > 3) dragRef.current.moved = true;
            dragRef.current.x = e.clientX;
            dragRef.current.y = e.clientY;
            setOrbit((prev) => ({
              ...prev,
              yaw: prev.yaw - dx * 0.008,
              pitch: Math.max(-0.55, Math.min(0.65, prev.pitch + dy * 0.006)),
            }));
          }}
          onPointerUp={() => {
            dragRef.current.active = false;
          }}
          onPointerLeave={() => {
            dragRef.current.active = false;
          }}
          onWheel={(e) => {
            e.preventDefault();
            setOrbit((prev) => ({
              ...prev,
              zoom: Math.max(0.65, Math.min(1.65, prev.zoom - e.deltaY * 0.001)),
            }));
          }}
        >
          {renderMode === '3d' ? (
            <div ref={containerRef} className="h-[460px] w-full cursor-grab active:cursor-grabbing" />
          ) : (
            <canvas
              ref={canvas2dRef}
              width={1020}
              height={460}
              onClick={handle2DClick}
              className="h-[460px] w-full cursor-pointer object-contain"
              aria-label="Interactive 2D Company Brain hierarchy fallback canvas"
            />
          )}

          <div
            className="pointer-events-none absolute bottom-3 left-3 rounded border px-2.5 py-1 text-[11px]"
            style={{
              borderColor: 'var(--ago-border)',
              backgroundColor: isDark ? 'rgba(21,25,33,0.88)' : 'rgba(255,255,255,0.9)',
              color: 'var(--ago-muted)',
            }}
          >
            Drag to orbit · Scroll to zoom · Click any node to open durable event popup
          </div>
        </div>
      )}

      {selectedNode && (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border px-4 py-3"
          style={{
            borderColor:
              selectedNode.persistedRun?.status === 'running'
                ? 'var(--ago-running)'
                : 'var(--ago-border)',
            backgroundColor: 'var(--ago-elevated)',
          }}
        >
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold">
                {selectedNode.codeName} — {selectedNode.roleTitle}
              </span>
              <ExecutionStateBadge state={selectedNode.executionState} compact />
              {selectedNode.activeProjectTitle && (
                <Badge tone="info">Project: {selectedNode.activeProjectTitle}</Badge>
              )}
            </div>
            <p className="text-xs" style={{ color: 'var(--ago-muted)' }}>
              Lifetime events: <strong className="ago-mono">{selectedNode.lifetimeEventCount}</strong> · Unread:{' '}
              <strong className="ago-mono">
                {Math.max(0, selectedNode.lifetimeEventCount - selectedNode.lastReadEventSeq)}
              </strong>{' '}
              · Workload: <span className="ago-mono">{selectedNode.workloadPct}%</span>
            </p>
          </div>
          <Button
            size="sm"
            variant="primary"
            leftIcon={<Eye className="h-3.5 w-3.5" />}
            onClick={() => openEmployeeEventModal(selectedNode.id)}
          >
            Inspect Event Log
          </Button>
        </div>
      )}

      {/* WCAG 2.1 AA Keyboard-accessible node directory */}
      <div>
        <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
          Keyboard-Accessible Node Selector ({state.nodes.length} nodes)
        </p>
        <div className="flex flex-wrap gap-1.5">
          {state.nodes.map((node) => {
            const unread = Math.max(0, node.lifetimeEventCount - node.lastReadEventSeq);
            const isRun = node.persistedRun?.status === 'running';
            return (
              <button
                key={node.id}
                type="button"
                onClick={() => {
                  setSelectedNodeId(node.id);
                  openEmployeeEventModal(node.id);
                }}
                className="ago-btn ago-btn-sm ago-btn-secondary"
                style={{
                  borderColor: isRun
                    ? 'var(--ago-running)'
                    : selectedNodeId === node.id
                    ? 'var(--ago-accent)'
                    : undefined,
                }}
              >
                <span className="font-semibold">{node.codeName}</span>
                {node.activeProjectTitle && (
                  <span className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    [{node.activeProjectTitle}]
                  </span>
                )}
                <span className="ago-mono text-[11px]" style={{ color: unread > 0 ? 'var(--ago-accent)' : 'var(--ago-subtle)' }}>
                  {node.lifetimeEventCount}/{unread}u
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
