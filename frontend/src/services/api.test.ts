// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getTrainingPlan, postTrainingRun } from './api';

afterEach(() => vi.unstubAllGlobals());

describe('getTrainingPlan', () => {
  it('waits for a run still being posted, so it is counted', async () => {
    // Node 25+ has its own, empty `localStorage` global that hides jsdom's
    vi.stubGlobal('localStorage', { getItem: () => null });
    const calls: string[] = [];
    let finishPost!: () => void;
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      calls.push(url);
      const ok = new Response('[]', { status: 200 });
      return url.endsWith('/runs')
        ? new Promise((resolve) => { finishPost = () => resolve(ok); })
        : Promise.resolve(ok);
    }));
    postTrainingRun('tactics', 1);
    const plan = getTrainingPlan();
    await Promise.resolve();
    expect(calls.some((u) => u.endsWith('/plan'))).toBe(false);
    finishPost();
    await plan;
    expect(calls.some((u) => u.endsWith('/plan'))).toBe(true);
  });
});
