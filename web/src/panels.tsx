/**
 * From @studioapps/ui (keep them in step). The two side panels, as in Ledger: on wide screens they sit at the window's left and right
 * edges, each resized by dragging the handle beside it and folded away with its arrow. Both stay
 * as they were left.
 *
 *   Left:  what needs doing. The same on every screen, so problems are never out of sight.
 *   Right: about what's on screen: help for it, or the selected thing at a glance.
 *
 * On narrower screens the panels become drawers, opened by <PanelButtons> in the toolbar
 * (the left one shows its count) and closed with Escape, the close button or a click outside.
 */

import type { ComponentChildren } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { isBoolean, usePref } from './prefs';
import { Splitter, usePanelWidths } from './splitter';

/** Panels sit beside the page from this width up. Keep in step with ui.css. */
export const WIDE_QUERY = '(min-width: 1400px)';

export interface PanelContent {
  title: string;
  body: ComponentChildren;
  /** Shown on the left panel's toolbar button when the panels are drawers. */
  count?: number;
}

// ---------------------------------------------------------------------------
// Shared state between the workspace and the toolbar buttons

type Side = 'left' | 'right';
interface PanelState {
  drawer: Side | null;
  leftCount: number;
  leftTitle: string;
  rightTitle: string;
}
let state: PanelState = { drawer: null, leftCount: 0, leftTitle: '', rightTitle: '' };
const listeners = new Set<() => void>();
function update(next: Partial<PanelState>): void {
  const changed = (Object.keys(next) as Array<keyof PanelState>).some((k) => state[k] !== next[k]);
  if (!changed) return;
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}
function usePanelState(): PanelState {
  const [, force] = useState(0);
  useEffect(() => {
    const l = () => force((n) => n + 1);
    listeners.add(l);
    return () => {
      listeners.delete(l);
    };
  }, []);
  return state;
}

/** Open or close a drawer from elsewhere, e.g. after choosing something on a narrow screen. */
export function openDrawer(side: Side | null): void {
  update({ drawer: side });
}

export function useWide(): boolean {
  const [wide, setWide] = useState(() => typeof matchMedia === 'function' && matchMedia(WIDE_QUERY).matches);
  useEffect(() => {
    const query = matchMedia(WIDE_QUERY);
    const changed = () => setWide(query.matches);
    query.addEventListener('change', changed);
    return () => query.removeEventListener('change', changed);
  }, []);
  return wide;
}

/** Keeps --bar-height in step with the app bar, so the panels fill the window below it. */
function useBarHeight(): void {
  useEffect(() => {
    const bar = document.querySelector<HTMLElement>('.app-bar');
    if (!bar) return;
    const set = () => document.documentElement.style.setProperty('--bar-height', `${bar.offsetHeight}px`);
    set();
    if (typeof ResizeObserver !== 'function') return;
    const watch = new ResizeObserver(set);
    watch.observe(bar);
    return () => watch.disconnect();
  }, []);
}

// ---------------------------------------------------------------------------
// The panels

export function SidePanel({ side, title, open, onToggle, children, drawer = false }: {
  side: Side;
  title: string;
  open: boolean;
  onToggle: () => void;
  children: ComponentChildren;
  drawer?: boolean;
}) {
  const word = title.toLowerCase();
  const arrow = side === 'left' ? (open ? '‹' : '›') : open ? '›' : '‹';
  return (
    <aside class={`side-panel side-panel--${side}${open ? '' : ' is-closed'}${drawer ? ' side-panel--drawer' : ''}`} aria-label={title}>
      <div class="side-panel__head">
        {open && <h2 class="side-panel__title">{title}</h2>}
        <button
          type="button"
          class="side-panel__toggle"
          aria-expanded={open}
          title={drawer ? `Close ${word}` : open ? `Hide ${word}` : `Show ${word}`}
          aria-label={drawer ? `Close ${word}` : open ? `Hide ${word}` : `Show ${word}`}
          onClick={onToggle}
        >
          {drawer ? '×' : arrow}
        </button>
      </div>
      {open && <div class="side-panel__body">{children}</div>}
    </aside>
  );
}

function Drawer({ side, content }: { side: Side; content: PanelContent }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>('.side-panel__toggle')?.focus();
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && openDrawer(null);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('keydown', escape);
      opener?.focus?.();
    };
  }, []);
  return (
    <div class={`drawer drawer--${side}`} ref={box}>
      <div class="drawer__backdrop" onClick={() => openDrawer(null)} />
      <SidePanel side={side} title={content.title} open drawer onToggle={() => openDrawer(null)}>
        {content.body}
      </SidePanel>
    </div>
  );
}

/**
 * The page with a panel on each side. `children` is the page itself (usually <main class="content">).
 * Leave out `right` for screens that have nothing to say there.
 */
export function Workspace({ left, right, children }: {
  left: PanelContent;
  right?: PanelContent;
  children: ComponentChildren;
}) {
  const wide = useWide();
  const box = useRef<HTMLDivElement>(null);
  const { widths, resize } = usePanelWidths(box);
  const [leftOpen, setLeftOpen] = usePref<boolean>('panel_left', true, isBoolean);
  const [rightOpen, setRightOpen] = usePref<boolean>('panel_right', true, isBoolean);
  const panels = usePanelState();
  useBarHeight();
  useEffect(() => {
    update({ leftCount: left.count ?? 0, leftTitle: left.title, rightTitle: right?.title ?? '' });
  }, [left.count, left.title, right?.title]);
  useEffect(() => {
    if (wide) update({ drawer: null });
  }, [wide]);
  useEffect(() => () => update({ drawer: null, leftTitle: '', rightTitle: '' }), []);

  if (!wide) {
    const drawer = panels.drawer === 'left' ? left : panels.drawer === 'right' ? right : undefined;
    return (
      <div class="workspace workspace--narrow" ref={box}>
        {children}
        {drawer && panels.drawer && <Drawer side={panels.drawer} content={drawer} />}
      </div>
    );
  }
  const leftWidth = leftOpen ? `${widths.left}px` : '40px';
  const rightWidth = right ? (rightOpen ? `${widths.right}px` : '40px') : '0px';
  return (
    <div class={`workspace${right ? '' : ' workspace--no-right'}`} ref={box} style={`--left: ${leftWidth}; --right: ${rightWidth}`}>
      <SidePanel side="left" title={left.title} open={leftOpen} onToggle={() => setLeftOpen(!leftOpen)}>
        {left.body}
      </SidePanel>
      {leftOpen ? (
        <Splitter side="left" width={widths.left} onResize={(w) => resize('left', w)} label={`Resize ${left.title.toLowerCase()}`} />
      ) : <span class="splitter-gap" />}
      {children}
      {right && (rightOpen ? (
        <Splitter side="right" width={widths.right} onResize={(w) => resize('right', w)} label={`Resize ${right.title.toLowerCase()}`} />
      ) : <span class="splitter-gap" />)}
      {right && (
        <SidePanel side="right" title={right.title} open={rightOpen} onToggle={() => setRightOpen(!rightOpen)}>
          {right.body}
        </SidePanel>
      )}
    </div>
  );
}

/** Toolbar buttons that open the panels as drawers on narrower screens. Hidden on wide ones. */
export function PanelButtons() {
  const panels = usePanelState();
  if (!panels.leftTitle) return null;
  return (
    <span class="panel-buttons">
      <button type="button" class="app-bar__link app-bar__button" aria-expanded={panels.drawer === 'left'}
              onClick={() => openDrawer(panels.drawer === 'left' ? null : 'left')}>
        {panels.leftTitle}
        {panels.leftCount > 0 && <span class="app-bar__count" aria-label={`${panels.leftCount} items`}>{panels.leftCount}</span>}
      </button>
      {panels.rightTitle && (
        <button type="button" class="app-bar__link app-bar__button" aria-expanded={panels.drawer === 'right'}
                onClick={() => openDrawer(panels.drawer === 'right' ? null : 'right')}>
          {panels.rightTitle}
        </button>
      )}
    </span>
  );
}
