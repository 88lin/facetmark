/**
 * Hand-translated stub of karakeep's `packages/shared/search.ts`.
 *
 * The upstream file derives `BookmarkSearchDocument` from a zod schema and
 * imports `PluginManager`, so it cannot be dropped in here without pulling zod
 * and the rest of `@karakeep/shared` along with it. This file states the same
 * types directly, with the zod inference resolved by hand:
 *
 *   - `z.string().nullish()`          -> `key?: string | null`
 *   - `z.date().nullish()`            -> `key?: Date | null`
 *   - `z.array(z.string()).default([])` -> `tags: string[]`  (output type, required)
 *
 * Provenance is pinned in ../../upstream-pins.json by git blob SHA. The
 * scheduled workflow checks the latest release. Use KARAKEEP_REF to inspect
 * a different tag with ../../check-upstream-drift.sh.
 */

export interface BookmarkSearchDocument {
  id: string;
  userId: string;
  url?: string | null;
  title?: string | null;
  linkTitle?: string | null;
  description?: string | null;
  content?: string | null;
  metadata?: string | null;
  fileName?: string | null;
  createdAt?: string | null;
  note?: string | null;
  summary?: string | null;
  tags: string[];
  publisher?: string | null;
  author?: string | null;
  datePublished?: Date | null;
  dateModified?: Date | null;
}

export type SortOrder = "asc" | "desc";
export type SortableAttributes = "createdAt";

export type FilterableAttributes = "id";
export type FilterQuery =
  | {
      type: "eq";
      field: FilterableAttributes;
      value: string;
    }
  | {
      type: "in";
      field: FilterableAttributes;
      values: string[];
    };

export interface SearchResult {
  id: string;
  score?: number;
}

export interface SearchOptions {
  userId: string;
  query: string;
  filter?: FilterQuery[];
  limit?: number;
  offset?: number;
  sort?: { field: SortableAttributes; order: SortOrder }[];
}

export interface SearchResponse {
  hits: SearchResult[];
  totalHits?: number;
  processingTimeMs: number;
}

export interface IndexingOptions {
  /**
   * Whether to batch requests. Defaults to true.
   * Set to false to bypass batching for improved reliability (e.g., on retries).
   */
  batch?: boolean;
}

export interface DeleteDocumentsOptions extends IndexingOptions {
  userId?: string;
}

export interface SearchIndexClient {
  addDocuments(
    documents: BookmarkSearchDocument[],
    options?: IndexingOptions,
  ): Promise<void>;
  deleteDocuments(ids: string[], options?: DeleteDocumentsOptions): Promise<void>;
  deleteUserDocuments(userId: string): Promise<void>;
  search(options: SearchOptions): Promise<SearchResponse>;
  clearIndex(): Promise<void>;
}

export declare function getSearchClient(): Promise<SearchIndexClient | null>;
