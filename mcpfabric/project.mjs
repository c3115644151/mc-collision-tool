// Identity of the mod this preview harness drives: read from the project, never hard-coded.
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

export const ROOT = resolve(import.meta.dirname, '../..');
const props = readFileSync(join(ROOT, 'gradle.properties'), 'utf8');
export const MOD_ID = /^mod_id=(.+)$/m.exec(props)?.[1].trim() ?? 'mod';
export const PREVIEW_PROP = MOD_ID + '.dev_preview=true';
export const RESOURCE_COMMAND = MOD_ID + '_preview reload';

export function pascal(id) {
  return id.split(/[_-]/).filter(Boolean).map((part) => part[0].toUpperCase() + part.slice(1)).join('');
}

export const DEFAULT_WORLD = 'sp:' + pascal(MOD_ID) + 'VisualPreview';
