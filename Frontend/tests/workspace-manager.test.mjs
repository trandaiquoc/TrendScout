import assert from 'node:assert/strict';
import test from 'node:test';
import { workspaceRecoveryDetails } from '../public/modules/workspace-manager.js';

test('recovery status lists invalid and staged generation identifiers without unbounded output', () => {
  const recovery = {
    invalid_generations: [{ generation_id: 'a'.repeat(32), code: 'GENERATION_CHECKSUM_MISMATCH' }],
    uncommitted_generations: ['b'.repeat(32), 'c'.repeat(32), 'd'.repeat(32), 'e'.repeat(32)],
  };

  assert.equal(workspaceRecoveryDetails(recovery), [
    `${'a'.repeat(32)} (GENERATION_CHECKSUM_MISMATCH)`,
    `${'b'.repeat(32)} (uncommitted)`,
    `${'c'.repeat(32)} (uncommitted)`,
    `${'d'.repeat(32)} (uncommitted)`,
    '+1 more',
  ].join('; '));
});

test('recovery status includes workspace integrity errors', () => {
  assert.equal(workspaceRecoveryDetails({
    invalid_generations: [], uncommitted_generations: [], integrity_error: 'GENERATION_PARENT_MISSING',
  }), 'workspace (GENERATION_PARENT_MISSING)');
});
