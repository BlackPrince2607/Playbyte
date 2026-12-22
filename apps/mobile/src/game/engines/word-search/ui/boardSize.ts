/** Square board side that fits inside the measured slot without clipping chrome. */
export function wordSearchBoardSide(width: number, height: number, maxSide: number): number {
  if (!(width > 0) || !(height > 0) || !(maxSide > 0)) return 0;
  return Math.floor(Math.min(width, height, maxSide));
}

export function wordSearchCellSize(side: number, gridSize: number): number {
  if (!(side > 0) || !(gridSize > 0)) return 0;
  return Math.max(1, Math.floor(side / gridSize));
}

/** Keep letters inside the cell when the feed card shrinks the grid. */
export function wordSearchLetterSize(cell: number): number {
  if (!(cell > 0)) return 0;
  return Math.max(9, Math.floor(cell * 0.52));
}
