export function parse(xml: string): unknown;
export function parseOpenStep(input: string): unknown;
export function parseBinary(data: Uint8Array): unknown;
export function build(obj: unknown, opts?: unknown): string;
export function buildBinary(obj: unknown, opts?: unknown): Uint8Array;
