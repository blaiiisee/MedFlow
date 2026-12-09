import { BadGatewayException, GatewayTimeoutException, HttpException, Injectable } from '@nestjs/common';
import { isIPv4 } from 'node:net';

export interface DocumentPage {
  page: number;
  markdown: string;
  result: Record<string, unknown>;
}

export interface Extraction {
  filename: string;
  status: 'ok';
  page_count: number;
  processing_ms: number;
  markdown: string;
  pages: DocumentPage[];
  warnings: string[];
}

@Injectable()
export class PaddleOcrService {
  async extract(filename: string, contents: Buffer): Promise<Extraction> {
    const base = new URL(process.env.PADDLEOCR_BASE_URL ?? 'http://127.0.0.1:8001');
    const key = process.env.PADDLEOCR_API_KEY;
    const timeout = Number(process.env.PADDLEOCR_TIMEOUT_MS ?? 180000);
    const [a, b] = base.hostname.split('.').map(Number);
    const privateHost = isIPv4(base.hostname) && (
      a === 127 || a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31)
    );
    if (!privateHost || !['http:', 'https:'].includes(base.protocol) || base.username || base.password ||
        !key || !Number.isSafeInteger(timeout) || timeout <= 0) {
      throw new Error('Configure a private OCR address, API key and positive timeout.');
    }
    const form = new FormData();
    form.set('file', new Blob([Uint8Array.from(contents)]), filename);
    const deadline = AbortSignal.timeout(timeout);
    try {
      const response = await fetch(new URL('/extract', base), {
        method: 'POST', headers: { Authorization: `Bearer ${key}` },
        body: form, signal: deadline, redirect: 'error',
      });
      if (!response.ok) {
        const status = [413, 415, 422, 429, 503].includes(response.status) ? response.status : 502;
        throw new HttpException(`Document extraction returned HTTP ${response.status}.`, status);
      }
      const data = await response.json() as Extraction;
      if (data.status !== 'ok' || !Array.isArray(data.pages) || data.page_count !== data.pages.length ||
          !data.page_count || !data.pages.every((p, i) => p.page === i + 1 && typeof p.markdown === 'string')) {
        throw new BadGatewayException('Invalid OCR page response.');
      }
      return data;
    } catch (error) {
      if (error instanceof HttpException) throw error;
      if (deadline.aborted) throw new GatewayTimeoutException('Document extraction timed out.');
      throw new BadGatewayException('Document extraction failed.');
    }
  }
}
