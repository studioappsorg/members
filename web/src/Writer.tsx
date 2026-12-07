/**
 * The writing editor: Milkdown Crepe (MIT), so writers see headings, lists and pictures as they'll
 * look. What's saved is plain Markdown. Pictures are uploaded, and written pic/<file id>.
 */

import { Crepe, CrepeFeature } from '@milkdown/crepe';
import { useEffect, useRef } from 'preact/hooks';
import { BASE } from './base';
import { uploadFile } from './upload';

export function Writer({ value, onValue, label, portal }: { value: string; onValue: (markdown: string) => void; label: string; portal: string }) {
  const host = useRef<HTMLDivElement>(null);
  const latest = useRef(onValue);
  latest.current = onValue;
  useEffect(() => {
    if (!document.querySelector('link[data-writer]')) {
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = `${BASE}writer.css`;
      link.setAttribute('data-writer', '');
      document.head.appendChild(link);
    }
    if (!host.current) return;
    const upload = async (file: File) => `pic/${(await uploadFile(file, { picture: true })).id}`;
    const crepe = new Crepe({
      root: host.current,
      defaultValue: value,
      features: { [CrepeFeature.Latex]: false, [CrepeFeature.AI]: false, [CrepeFeature.TopBar]: true },
      featureConfigs: {
        [CrepeFeature.Placeholder]: { text: 'Start writing, or type / for headings, lists and pictures', mode: 'doc' },
        [CrepeFeature.ImageBlock]: {
          onUpload: upload, blockOnUpload: upload, inlineOnUpload: upload,
          proxyDomURL: (url: string) => (url.startsWith('pic/') ? `${portal}/${url}` : url),
          blockCaptionPlaceholderText: "Describe the picture (for people who can't see it)",
        },
      },
    });
    crepe.on((listen) => { listen.markdownUpdated((_ctx, markdown, before) => { if (markdown !== before) latest.current(markdown); }); });
    void crepe.create();
    return () => { void crepe.destroy(); };
  }, []);
  return <div class="writer" role="group" aria-label={label}><div ref={host} /></div>;
}
