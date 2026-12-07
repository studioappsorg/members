/**
 * From @studioapps/ui (keep them in step). Drag handles for the side panels: drag with the mouse or a finger, or focus one and use the
 * arrow keys (Shift for bigger steps); double-click puts the panel back to its usual width.
 * Widths are remembered per app.
 */

import { useEffect, useRef, useState } from 'preact/hooks';
import { getPref, setPref } from './prefs';

export interface PanelWidths {
  left: number;
  right: number;
}

export const PANEL_DEFAULTS: PanelWidths = { left: 290, right: 320 };
export const PANEL_LIMITS = { left: [220, 520], right: [240, 560] } as const;
/** The page in the middle always keeps at least this much room. */
export const CONTENT_MIN = 760;
const KEY = 'side-panels';

const isWidths = (value: unknown): value is PanelWidths =>
  typeof value === 'object' && value !== null &&
  typeof (value as PanelWidths).left === 'number' && typeof (value as PanelWidths).right === 'number';

/** Keep `value` within the side's limits and the room left beside the other panel. */
export function clampWidth(side: keyof PanelWidths, value: number, other: number, total: number): number {
  const [min, max] = PANEL_LIMITS[side];
  const room = total - other - CONTENT_MIN - 12; // 12: the two handles
  return Math.round(Math.max(min, Math.min(max, room, value)));
}

/** Panel widths, kept within limits for the space available, and remembered. */
export function usePanelWidths(container: { current: HTMLElement | null }) {
  const [widths, setWidths] = useState<PanelWidths>(() => getPref(KEY, PANEL_DEFAULTS, isWidths));
  const total = () => container.current?.clientWidth ?? window.innerWidth;

  const resize = (side: keyof PanelWidths, value: number) =>
    setWidths((current) => {
      const other = side === 'left' ? current.right : current.left;
      const next = { ...current, [side]: clampWidth(side, value, other, total()) };
      setPref(KEY, next);
      return next;
    });

  // Keep both panels within range when the window gets narrower.
  useEffect(() => {
    const fit = () => setWidths((current) => {
      const left = clampWidth('left', current.left, current.right, total());
      return { left, right: clampWidth('right', current.right, left, total()) };
    });
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);

  return { widths, resize };
}

export function Splitter({ side, width, onResize, label }: {
  side: keyof PanelWidths;
  width: number;
  onResize: (width: number) => void;
  label: string;
}) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  const [active, setActive] = useState(false);
  const [readout, setReadout] = useState<{ y: number; visible: boolean }>({ y: 0, visible: false });
  const hide = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flash = (y?: number) => {
    if (hide.current) clearTimeout(hide.current);
    setReadout((r) => ({ y: y ?? r.y, visible: true }));
    hide.current = setTimeout(() => setReadout((r) => ({ ...r, visible: false })), 900);
  };
  const yIn = (e: MouseEvent) => e.clientY - (e.currentTarget as HTMLElement).getBoundingClientRect().top;
  const [min, max] = PANEL_LIMITS[side];
  // Dragging right widens the left panel but narrows the right one.
  const direction = side === 'left' ? 1 : -1;

  const end = () => {
    if (!drag.current) return;
    drag.current = null;
    setActive(false);
    document.body.classList.remove('is-resizing');
    flash();
  };

  return (
    <div
      class={`splitter${active ? ' is-active' : ''}`}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={width}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      title="Drag to resize. Double-click to reset."
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { x: e.clientX, width };
        setActive(true);
        if (hide.current) clearTimeout(hide.current);
        setReadout({ y: yIn(e), visible: true });
        document.body.classList.add('is-resizing');
      }}
      onPointerMove={(e) => {
        if (!drag.current) return;
        onResize(drag.current.width + direction * (e.clientX - drag.current.x));
        setReadout({ y: yIn(e), visible: true });
      }}
      onPointerUp={end}
      onPointerCancel={end}
      onLostPointerCapture={end}
      onDblClick={(e) => {
        onResize(PANEL_DEFAULTS[side]);
        flash(yIn(e));
      }}
      onKeyDown={(e) => {
        const step = e.shiftKey ? 64 : 16;
        const keys: Record<string, number> = {
          ArrowLeft: width - direction * step,
          ArrowRight: width + direction * step,
          Home: min,
          End: max,
        };
        const next = keys[e.key];
        if (next === undefined) return;
        e.preventDefault();
        onResize(next);
        const middle = (e.currentTarget as HTMLElement).getBoundingClientRect().height / 2;
        flash(readout.visible ? undefined : middle);
      }}
    >
      {readout.visible && (
        <span class={`splitter__readout splitter__readout--${side}`} style={{ top: `${readout.y}px` }} aria-hidden="true">
          {width} px{width <= min ? ' · min' : width >= max ? ' · max' : ''}
        </span>
      )}
    </div>
  );
}
