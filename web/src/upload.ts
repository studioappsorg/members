/** Sending a file: straight to the business's file storage, or to this server when there is none. */

import { API_ROOT } from './base';
import { api, csrf, type FileInfo } from './api';
import { UserError } from './ui';

export async function uploadFile(file: File, options: { file_id?: string; picture?: boolean; onProgress?: (part: number) => void } = {}): Promise<FileInfo> {
  const { onProgress, ...rest } = options;
  const start = await api<{ id: string; url: string; direct: boolean }>('/files/uploads', 'POST', {
    filename: file.name, size: file.size, content_type: file.type, ...rest,
  });
  await new Promise<void>((resolve, reject) => {
    const request = new XMLHttpRequest(); // fetch can't report upload progress
    request.open('PUT', start.direct ? start.url : `${API_ROOT}${start.url}`);
    if (!start.direct) request.setRequestHeader('X-CSRF-Token', csrf() ?? '');
    request.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    request.onload = () => request.status < 300 ? resolve() : reject(new UserError(`The upload was refused (${request.status}).`));
    request.onerror = () => reject(new UserError(start.direct
      ? "Couldn't reach the file storage. Check that its CORS rules allow this site (Settings > Files)."
      : "The upload didn't get through. Check your connection and try again."));
    request.send(file);
  });
  return api<FileInfo>(`/files/uploads/${start.id}/complete`, 'POST');
}

export function size(bytes: number): string {
  let n = bytes;
  for (const unit of ['bytes', 'KB', 'MB']) {
    if (n < 1000) return `${Math.round(n)} ${unit}`;
    n /= 1000;
  }
  return `${n.toFixed(1)} GB`;
}
