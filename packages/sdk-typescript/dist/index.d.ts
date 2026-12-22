export declare class APIError extends Error {
    readonly status: number;
    readonly code: string;
    readonly requestId: string | null;
    constructor(status: number, code: string, message: string, requestId: string | null);
}
interface Options {
    data?: unknown;
    query?: Record<string, string | number>;
    key?: string;
    signal?: AbortSignal;
}
export interface Row<T> {
    id: string;
    kind: string;
    revision: number;
    data: T;
    user_id: string;
    created_at: string;
    updated_at: string;
}
export interface Page<T> {
    items: Row<T>[];
    limit: number;
    offset: number;
    total: number;
}
export declare class ECOClient {
    private token?;
    private fetcher;
    private readonly origin;
    constructor(origin: string, token?: string | undefined, fetcher?: typeof fetch);
    request<T>(method: string, path: string, options?: Options): Promise<T>;
    login(username: string, password: string): Promise<{
        id: string;
        username: string;
    }>;
    memories(q?: string, offset?: number, limit?: number): Promise<Page<{
        content: string;
        type: string;
    }>>;
    projects(offset?: number, limit?: number): Promise<Page<{
        name: string;
    }>>;
    proposeIssue(projectId: string, title: string, description: string, key: string): Promise<{
        item: Row<{
            title: string;
        }>;
    }>;
    confirmProposal(projectId: string, proposalId: string, revision: number, confirmed: true, key: string): Promise<{
        status: string;
        item: Row<{
            title: string;
        }>;
    }>;
    tasks(): Promise<Page<{
        title: string;
    }>>;
    engineeringProjects(): Promise<Page<{
        name: string;
    }>>;
    records(project_id: string, kind: "tasks" | "events" | "files" | "tags", q?: string): Promise<Page<Record<string, unknown>>>;
    streamChat(text: string, onDelta: (text: string) => void, model?: string, consent?: boolean, signal?: AbortSignal): Promise<string>;
}
export {};
