// Generated from FastAPI. Run npm run contracts:generate to update.
export interface paths {
    "/api/access/pair": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["PairIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/access/url": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["ResourceIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ResourceGrant"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/assets": {
        get: {
            parameters: { query?: {
                kind?: ("image" | "model" | "video" | "audio" | "file") | null;
                project_id?: string | null;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/capabilities/creation": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["CreationCapabilityInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CapabilityCheck"][]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/capabilities/status": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/cloud-model": {
        get: {
            parameters: { query?: {
                refresh?: boolean;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CloudStatus"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/active": {
        put: {
            requestBody: { content: { "application/json": components["schemas"]["CloudSelection"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CloudStatus"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/model": {
        put: {
            requestBody: { content: { "application/json": components["schemas"]["CloudModelChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CloudStatus"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/recharges": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["RechargeInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["RechargeOrder"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/recharges/{order_id}/refresh": {
        post: {
            parameters: { path: {
                order_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["RechargeOrder"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/runs/{run_id}/charges": {
        get: {
            parameters: { query?: {
                limit?: number;
                offset?: number;
            }; path: {
                run_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["RunCharges"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/cloud-model/session": {
        post: {
            requestBody: { content: { "application/json": {
                password: string;
                username: string;
            }; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CloudStatus"]; }; };
            };
        };
        delete: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CloudStatus"]; }; };
            };
        };
    };
    "/api/cloud-model/wallet": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["Wallet"]; }; };
            };
        };
    };
    "/api/community/posts": {
        get: {
            parameters: { query?: {
                limit?: number;
                offset?: number;
                project_id?: string | null;
                tag?: string | null;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["PostIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                204: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PostPatchIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/comments": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CommentIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/like": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/releases": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ReleaseIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/releases/{release_id}/confirm-public-play": {
        post: {
            parameters: { path: {
                post_id: string;
                release_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PublicPlayIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/releases/{release_id}/download": {
        get: {
            parameters: { path: {
                post_id: string;
                release_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/sale": {
        get: {
            parameters: { query?: {
                offset?: number;
            }; path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { query: {
                filename: string;
                price_cents: number;
                release_id: string;
            }; path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SaleStatus"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/community/posts/{post_id}/sale/orders/{oid}": {
        post: {
            parameters: { path: {
                oid: string;
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["OrderAction"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/context/preview": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["ContextPreview"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/creation/discuss": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["DiscussionRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DiscussionTurn"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/catalog": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/development/drafts": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["DraftCreate"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}": {
        get: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftSave"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/cancel": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftVersion"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/generate": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftGenerate"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/install": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftVersion"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/restore": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftRestore"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/trial-capabilities": {
        get: {
            parameters: { query?: {
                engine?: string;
                expected_version?: number | null;
                shared_mcps?: boolean;
            }; path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CapabilityCheck"][]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/drafts/{identity}/trials": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DraftTrial"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/from-project": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["DraftFromProject"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/development/projects/{project_id}/source": {
        get: {
            parameters: { path: {
                project_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/effects/recommend": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["RecommendEffectsIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/effects/remix": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["RemixEffectIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/engines": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/engines/paths": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/engines/toolchains": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/examples": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/examples/{example_id}/cover": {
        get: {
            parameters: { path: {
                example_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "image/webp": string; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/examples/{example_id}/preview": {
        get: {
            parameters: { path: {
                example_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/examples/{example_id}/remix": {
        post: {
            parameters: { path: {
                example_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/blender-rt": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        patch: {
            requestBody: { content: { "application/json": components["schemas"]["PluginToggle"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/blender-rt/start": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/extensions/blender-rt/test": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/extensions/catalog": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/extensions/catalog/{slug}/install": {
        post: {
            parameters: { query?: {
                expected_version?: number | null;
                skill?: string | null;
            }; path: {
                slug: string;
            }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/catalog/{slug}/mcp/{key}": {
        post: {
            parameters: { path: {
                key: string;
                slug: string;
            }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/computer-use": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ComputerUseCatalog"]; }; };
            };
        };
    };
    "/api/extensions/mcp": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["MCPInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/mcp/{item_id}": {
        put: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["MCPInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/mcp/{item_id}/test": {
        post: {
            parameters: { path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/plugins": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["PluginInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/plugins/{item_id}": {
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PluginToggle"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/plugins/preview": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["PluginInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/extensions/project-types": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/game-components": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/game-components/validate": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["GameComponent"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/health": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HealthStatus"]; }; };
            };
        };
    };
    "/api/knowledge": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["KnowledgeInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-sources": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["SourceInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-sources/{source_id}": {
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                source_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                source_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SourcePatch"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-sources/{source_id}/resolve": {
        post: {
            parameters: { path: {
                source_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ResolveInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-sources/{source_id}/stop": {
        post: {
            parameters: { path: {
                source_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-sources/{source_id}/sync": {
        post: {
            parameters: { path: {
                source_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SyncInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge-space": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/knowledge/{item_id}": {
        put: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["KnowledgeInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge/{item_id}/check-citations": {
        post: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CitationCheckIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge/{item_id}/restore": {
        post: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["KnowledgeRestore"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge/game-wiki/search": {
        get: {
            parameters: { query: {
                platform: string;
                q: string;
                version?: string | null;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/knowledge/godot-wiki/search": {
        get: {
            parameters: { query: {
                q: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/onboarding": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["OnboardingStatus"]; }; };
            };
        };
    };
    "/api/onboarding/complete": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["OnboardingStatus"]; }; };
            };
        };
    };
    "/api/projects": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ProjectRecord"][]; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["ProjectIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ProjectRecord"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ProjectRecord"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProjectDetails"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ProjectRecord"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/adaptive-director": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DirectorInfo"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DirectorChange"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DirectorInfo"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/adaptive-director/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DirectorChange"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CreativePreview"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/adaptive-director/remove": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TuningRevision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DirectorInfo"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/agentic-hub/export": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProjectHubExport"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/agentic-hub/publish": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProjectHubPublish"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/artifact": {
        get: {
            parameters: { query: {
                path: string;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/asset-library": {
        get: {
            parameters: { query?: {
                kind?: ("image" | "model" | "audio" | "video") | null;
                query?: string;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/asset-library/reuse": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ReuseProjectAsset"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/assets": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/avatar-animations/bakes": {
        get: {
            parameters: { query?: {
                source_asset_id?: string;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BakeMotion"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/avatar-animations/bakes/{request_id}": {
        get: {
            parameters: { path: {
                pid: string;
                request_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/avatar-animations/export": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExportMotions"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/build": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BuildIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasSnapshot"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SaveIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasSaveResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow": {
        get: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CreateIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/approve": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ApproveIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/assemble": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["AssemblyIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/avatar-settings": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["AvatarSettingsIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/blender-frame": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/edit-copy": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["EditCopyIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/export": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ruojing__character_workflow__ChangeIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/external": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExternalIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/fork": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ForkIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/handoff": {
        get: {
            parameters: { query: {
                method?: string;
                stage: string;
                version_id: string;
            }; path: {
                nid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/import-check": {
        get: {
            parameters: { query: {
                asset_id: string;
                stage: string;
                tool?: ("blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other") | null;
                version_id: string;
            }; path: {
                nid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/parts": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PartsIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/parts-check": {
        get: {
            parameters: { query: {
                asset_id: string;
                version_id: string;
            }; path: {
                nid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/proportions": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProportionIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/render-sequence": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RenderSequenceIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/repair": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RepairIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/restore": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ruojing__character_workflow__RestoreIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/start": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ruojing__character_workflow__StartIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/validate": {
        post: {
            parameters: { path: {
                nid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ValidateIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/apply": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ApplyIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasApplyResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/assist": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["AssistIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/balance": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasBalanceReport"] | null; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BalanceIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasBalanceReport"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/binding": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BindingIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["BindingResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/bindings": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody?: { content: { "application/json": components["schemas"]["CompileIn"] | null; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/blockout/fit": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FitIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/blockout/plan": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PlanIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/compile": {
        post: {
            parameters: { query?: {
                team_id?: string | null;
            }; path: {
                pid: string;
            }; };
            requestBody?: { content: { "application/json": components["schemas"]["CompileIn"] | null; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/contract": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ContractState"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/contract/compile": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CompiledContract"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/design-package": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DesignPackageIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/drift": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DriftState"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DriftRunIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DriftReport"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/effects/compose": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ComposeEffectIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/entity-map": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasEntityMap"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/experience": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceState"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExperienceGoal"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceGoal"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExperienceRunIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceReport"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/experience/{report_id}/apply": {
        post: {
            parameters: { path: {
                pid: string;
                report_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CanvasApplyResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/extract": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody?: { content: { "application/json": components["schemas"]["ExtractIn"] | null; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/generations": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["GenerateIn"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/generations/{job_id}": {
        get: {
            parameters: { path: {
                job_id: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/generations/{job_id}/resume": {
        post: {
            parameters: { path: {
                job_id: string;
                pid: string;
            }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/generations/state": {
        get: {
            parameters: { query?: {
                since?: string | null;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/office-preview": {
        post: {
            parameters: { query: {
                filename: string;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/playtests/{node_id}": {
        get: {
            parameters: { path: {
                node_id: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                node_id: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CanvasPlaytestIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/production": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProductionIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/run": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody?: { content: { "application/json": components["schemas"]["CanvasRunIn"] | null; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/runtime/export": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RuntimeExportIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/telemetry/{post_id}": {
        get: {
            parameters: { query?: {
                retention_days?: number | null;
            }; path: {
                pid: string;
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TelemetrySummary"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/validate": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SaveIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/variants": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["VariantState"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["VariantCompareIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["VariantComparisonReport"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/variants/{report_id}/apply/{variant_id}": {
        post: {
            parameters: { path: {
                pid: string;
                report_id: string;
                variant_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["VariantApplyIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["VariantApplyResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/workflows": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ruojing__canvas_workflows__StartIn"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/workflows/{workflow_id}/cancel": {
        post: {
            parameters: { path: {
                pid: string;
                workflow_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/workflows/{workflow_id}/retry": {
        post: {
            parameters: { path: {
                pid: string;
                workflow_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RetryIn"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/canvas/workflows/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PreviewIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/co-play/adopt": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CoPlayAdopt"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/co-play/variants": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CoPlayRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CoPlayVariants"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/commerce": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ProductFields"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/commerce/download": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/components": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["InstallGameComponent"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/components/{component_id}": {
        delete: {
            parameters: { path: {
                component_id: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/components/{component_id}/manifest": {
        get: {
            parameters: { path: {
                component_id: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/components/{component_id}/preview": {
        post: {
            parameters: { path: {
                component_id: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ComponentPreviewIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/console": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ConsoleIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/conversations": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CreateChat"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/conversations/{cid}/activate": {
        post: {
            parameters: { path: {
                cid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/conversations/{cid}/search": {
        get: {
            parameters: { query: {
                cursor?: string | null;
                limit?: number;
                q: string;
            }; path: {
                cid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/creative-director": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CreativeDeck"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/creative-director/create": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CreativeCreate"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["PrototypeProject"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/creative-director/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CreativeChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CreativePreview"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/delivery": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/design-experiments": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DesignNotebook"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SaveExperiment"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DesignNotebook"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/design-experiments/{identity}/proof": {
        get: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TrialPair"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/design-experiments/compare": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["VersionTrial"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ComparisonProof"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/design-experiments/edit": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["EditExperiment"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DesignNotebook"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/doctor": {
        get: {
            parameters: { query?: {
                role?: string | null;
                scope?: "expert" | "team" | "canvas" | "agent";
                task?: "auto" | "playtest" | "blender" | "engine";
                team_id?: string | null;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/documentary": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FilmRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["DevelopmentFilm"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/download": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/evolution": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["EvolutionResult"] | null; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["EvolutionRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["EvolutionResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/evolution/apply": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["EvolutionApply"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/evolution/fusion": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["FusionResult"] | null; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FusionRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["FusionResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/evolution/fusion/apply": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FusionChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/evolution/fusion/verify": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FusionChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["FusionResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/example-tuning": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BallSpeed"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/example-tuning/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BallSpeed"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/example-tuning/undo": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TuningRevision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/experience-goal": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceProgress"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["UpdateExperienceGoal"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceProgress"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/experience-goal/archive": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["GoalSnapshot"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceProgress"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/experience-goal/replay": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["GoalSnapshot"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExperienceProgress"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/file": {
        get: {
            parameters: { query: {
                path: string;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["FileSnapshot"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { query: {
                path: string;
            }; path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FileIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["FileSnapshot"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/files": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-audio": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["GameAudioInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-health": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["GameHealthReport"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-mind": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["GameMind"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-mind/assets": {
        get: {
            parameters: { query: {
                expected_revision: string;
                fps?: number | null;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["MindAssetGraph"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-mind/forecast": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ForecastRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TuningForecast"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-mind/impact": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TuningImpactRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TuningImpact"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-tuning": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SaveTuning"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/game-tuning/undo": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TuningRevision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/godot-feedback": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ApplyShield"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/godot-slots": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TrySlot"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/godot-slots/repair": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RepairSlot"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/images": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ImageIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/imports/local-model": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["LocalModelIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/iterations": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FeedbackIn"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/iterations/{identity}/draft": {
        get: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/mechanics": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["Gene"][]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/mechanics/create": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["KeepMechanic"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["PrototypeProject"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/mechanics/motion-example/create": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["KeepMotionExample"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["PrototypeProject"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/mechanics/motion-example/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["MotionExample"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExamplePreview"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/mechanics/solve": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["MechanicRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["MechanicResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/memories": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["MemoryCreate"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/memories/{mid}": {
        patch: {
            parameters: { path: {
                mid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["MemoryIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/memories/dream": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/memories/dreams": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/memories/dreams/{did}/undo": {
        post: {
            parameters: { path: {
                did: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/messages": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Submission"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/models": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ModelIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/native-play": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/pages/export": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PageExportIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/pages/preview": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PageIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-exploration": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExplorationState"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExploreRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExploreResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-exploration/apply": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExploreChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-exploration/verify": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ExploreChoice"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ExploreResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-lab": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["LabRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["LabResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-lab/hints": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["LabHints"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-lab/pin": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["LabPin"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/play-lab/trace": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["LabTraceRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["LabRecording"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/player-cohort": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CohortResult"] | null; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CohortRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["CohortResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/player-twin": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TwinResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/player-twin/calibrate": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Calibration"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TwinResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/player-twin/clear": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TuningRevision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TwinResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/player-twin/explore": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TwinRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TwinResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtest-baselines": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BaselineSource"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtest-baselines/{baseline_id}": {
        put: {
            parameters: { path: {
                baseline_id: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BaselineReplacement"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtest-baselines/record": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RecordedBaselineIn"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtest-branches": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["BranchComparisonIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtest-regression": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RegressionIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtests": {
        post: {
            parameters: { query?: {
                trace_dependencies?: boolean;
            }; path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PlayScenario"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/playtests/{evidence_id}/frames/{frame}": {
        get: {
            parameters: { path: {
                evidence_id: string;
                frame: number;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/preview": {
        get: {
            parameters: { query?: {
                snapshot?: boolean;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/promo": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/promo/captures": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CaptureIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/promo/poster": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PosterIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/promo/trailer": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TrailerIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "video/mp4": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/publication": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/publication/download": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PublicationIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/reports": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/reports/{name}": {
        get: {
            parameters: { path: {
                name: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/rule-checks": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["RuleSuite"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/runs": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Submission"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/runs/active": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/runs/page": {
        get: {
            parameters: { query?: {
                conversation_id?: string | null;
                cursor?: string | null;
                limit?: number;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/schedules": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ScheduleInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/schedules/{identity}": {
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                identity: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SchedulePatch"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/speech": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SpeechInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/template-sources": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/templates": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TemplateCreate"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/templates/draft": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TemplateSelection"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/transfer": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/undo-run": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["UndoIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/uploads": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["UploadIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/usage": {
        get: {
            parameters: { query?: {
                limit?: number;
            }; path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/verifications": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["VerificationIn"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/versions": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/versions/{vid}": {
        get: {
            parameters: { path: {
                pid: string;
                vid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/versions/{vid}/fork": {
        post: {
            parameters: { path: {
                pid: string;
                vid: string;
            }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/versions/{vid}/restore": {
        post: {
            parameters: { path: {
                pid: string;
                vid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ruojing__history_api__RestoreIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/wechat-preview": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WechatPreview"] | null; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/wechat-preview/review": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DeviceReview"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WechatPreview"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorkspaceUpdate"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/failure-patterns": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/failure-patterns/{identity}/candidate": {
        post: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["FailureCandidateInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skill-candidates": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CandidateInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/evaluate": {
        post: {
            parameters: { path: {
                cid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["EvaluationInput"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/publish": {
        post: {
            parameters: { path: {
                cid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CandidateAction"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/report": {
        get: {
            parameters: { query?: {
                evaluation_id?: string | null;
            }; path: {
                cid: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/resume": {
        post: {
            parameters: { path: {
                cid: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CandidateAction"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skills": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorkspaceSkillInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skills/{identity}": {
        put: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorkspaceSkillInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                identity: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skills/{identity}/restore": {
        post: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SkillRestore"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skills/{identity}/versions": {
        get: {
            parameters: { path: {
                identity: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/workspace/skills/distill": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["DistillInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model": {
        get: {
            parameters: { path: {
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WorldModel"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model/bindings": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorldBindingsRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WorldBindings"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model/experiment": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorldExperimentRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WorldExperimentResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model/godot": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["GodotObservationRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["GodotObservation"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model/rules": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorldRulesRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WorldRules"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/{pid}/world-model/source": {
        post: {
            parameters: { path: {
                pid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["WorldSourceRequest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["WorldSourceResult"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/open": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["ProjectOpen"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["ProjectRecord"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/projects/transfer": {
        post: {
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/providers": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/publications/gallery/download": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["GalleryIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/roles": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/runs/{rid}": {
        get: {
            parameters: { path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/cancel": {
        post: {
            parameters: { path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/events": {
        get: {
            parameters: { query?: {
                before_seq?: number | null;
                limit?: number;
            }; path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/mcp-apps/{aid}": {
        get: {
            parameters: { path: {
                aid: string;
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/mcp-apps/{aid}/requests": {
        post: {
            parameters: { path: {
                aid: string;
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["AppCall"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/mcp-apps/{aid}/requests/{call_id}/decision": {
        post: {
            parameters: { path: {
                aid: string;
                call_id: string;
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["AppDecision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/pause": {
        post: {
            parameters: { path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/permissions": {
        get: {
            parameters: { path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/permissions/{identity}": {
        post: {
            parameters: { path: {
                identity: string;
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["LivePermissionDecision"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/plan": {
        post: {
            parameters: { path: {
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["PlanDecisionIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/replay": {
        get: {
            parameters: { query?: {
                paged?: boolean;
            }; path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/replay/page": {
        get: {
            parameters: { query: {
                boundary: number;
                digest: string;
                length: number;
                offset: number;
            }; path: {
                rid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/resume": {
        post: {
            parameters: { path: {
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["ResumeIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/steering": {
        post: {
            parameters: { path: {
                rid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SteeringIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/steering/{sid}": {
        delete: {
            parameters: { path: {
                rid: string;
                sid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                rid: string;
                sid: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SteeringUpdateIn"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runs/{rid}/tasks/{tid}/changes": {
        get: {
            parameters: { path: {
                rid: string;
                tid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/runtime/capabilities": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": {
                    [key: string]: components["schemas"]["RuntimeContract"];
                }; }; };
            };
        };
    };
    "/api/runtime/overview": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/runtime/run-index/rebuild": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/settings": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        put: {
            requestBody: { content: { "application/json": {
                [key: string]: unknown;
            }; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/settings/defaults": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/settings/export": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/settings/model/test": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["ModelTest"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/settings/models": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/settings/tts/preview": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["SpeechInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "audio/mpeg": string; "audio/wav": string; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/assets": {
        get: {
            parameters: { query?: {
                keyword?: string;
                mine?: boolean;
                order_by?: "install_count" | "update_time" | "create_time";
                page?: number;
                page_size?: number;
                plugin_type?: "" | "skill" | "swarmskill" | "app" | "agent-plugin" | "system-plugin" | "agent-connector" | "agent-mcp" | "agent-template" | "agent-group" | "agent-expert" | "agent-expert-group";
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/assets/{asset_id}/versions/{version}": {
        get: {
            parameters: { path: {
                asset_id: string;
                version: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/config": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        put: {
            requestBody: { content: { "application/json": components["schemas"]["SkillMarketSettings"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/delete-version": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["DeleteVersion"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/download": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["Selection"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/install": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["Install"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/login": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/skill-market/login/{identity}": {
        get: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/preview": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["Selection"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/publish": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["Publish"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skill-market/test": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/skill-market/updates": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/skills": {
        get: {
            parameters: { query?: {
                project_id?: string | null;
                team_id?: string | null;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["SkillInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            requestBody: { content: { "application/json": components["schemas"]["PackSkillToggle"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skills/{item_id}": {
        put: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SkillInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        patch: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SkillToggle"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skills/{item_id}/restore": {
        post: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["SkillRestore"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skills/{item_id}/versions": {
        get: {
            parameters: { path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skills/presets": {
        get: {
            parameters: { query: {
                engine: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/skills/skillhub-export": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["SkillHubExport"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/storage": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/storage/clean": {
        post: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/teams": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
        post: {
            requestBody: { content: { "application/json": components["schemas"]["TeamInput"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/teams/{item_id}": {
        put: {
            parameters: { path: {
                item_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TeamInput"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { query: {
                version: number;
            }; path: {
                item_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/api/templates/{identity}": {
        get: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        delete: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                204: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates/{identity}/cover": {
        get: {
            parameters: { path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "image/webp": string; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates/{identity}/preview": {
        get: {
            parameters: { query?: {
                theme?: string | null;
            }; path: {
                identity: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates/{identity}/remix": {
        post: {
            parameters: { path: {
                identity: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TemplateRemix"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates/creation-plan": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["TemplateQuery"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/api/templates/recommend": {
        post: {
            requestBody: { content: { "application/json": components["schemas"]["TemplateQuery"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "text/html": string; }; };
            };
        };
    };
    "/community/play/{post_id}": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/boards/{board}": {
        get: {
            parameters: { path: {
                board: string;
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                board: string;
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Score"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/login": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Credentials"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/me": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/register": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Credentials"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/room": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/rooms": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["CreateRoom"]; }; };
            responses: {
                201: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/rooms/{code}": {
        put: {
            parameters: { path: {
                code: string;
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["StateWrite"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/rooms/{code}/join": {
        post: {
            parameters: { path: {
                code: string;
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/rooms/{code}/membership": {
        delete: {
            parameters: { path: {
                code: string;
                post_id: string;
            }; };
            responses: {
                204: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/saves": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/saves/{slot}": {
        get: {
            parameters: { path: {
                post_id: string;
                slot: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        put: {
            parameters: { path: {
                post_id: string;
                slot: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["StateWrite"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/session": {
        delete: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                204: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/shop": {
        get: {
            parameters: { path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/shop/checkout": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["Checkout"]; }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/shop/orders/{oid}/download": {
        get: {
            parameters: { path: {
                oid: string;
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
        post: {
            parameters: { path: {
                oid: string;
                post_id: string;
            }; };
            responses: {
                204: { headers: { [name: string]: unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/shop/orders/{oid}/query": {
        post: {
            parameters: { path: {
                oid: string;
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/telemetry": {
        post: {
            parameters: { path: {
                post_id: string;
            }; };
            requestBody: { content: { "application/json": components["schemas"]["TelemetryEvent"]; }; };
            responses: {
                202: { headers: { [name: string]: unknown; }; content: { "application/json": {
                    [key: string]: boolean;
                }; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/player/telemetry/summary": {
        get: {
            parameters: { query?: {
                retention_days?: number | null;
            }; path: {
                post_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["TelemetrySummary"]; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/releases/{release_id}": {
        get: {
            parameters: { path: {
                post_id: string;
                release_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/releases/{release_id}/": {
        get: {
            parameters: { path: {
                post_id: string;
                release_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/{post_id}/releases/{release_id}/{asset}": {
        get: {
            parameters: { path: {
                asset: string;
                post_id: string;
                release_id: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/community/play/sdk/host.js": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/community/play/sdk/player.css": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/community/play/sdk/player.js": {
        get: {
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
            };
        };
    };
    "/files/{pid}/{path}": {
        get: {
            parameters: { query?: {
                download?: boolean;
            }; path: {
                path: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
    "/play/{pid}/{path}": {
        get: {
            parameters: { path: {
                path: string;
                pid: string;
            }; };
            responses: {
                200: { headers: { [name: string]: unknown; }; content: { "application/json": unknown; }; };
                422: { headers: { [name: string]: unknown; }; content: { "application/json": components["schemas"]["HTTPValidationError"]; }; };
            };
        };
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AcceptanceContract */
        AcceptanceContract: {
            /** Criteria */
            criteria: components["schemas"]["Criterion"][];
            /** Goal */
            goal: string;
            /**
             * Scope
             * @description 完整游戏 / 已有项目增量 / 资产 / 演出
             * @default increment
             * @enum {string}
             */
            scope?: "game" | "increment" | "asset" | "presentation";
            /**
             * Visual Targets
             * @description 参考图对照标准；criterion_id 对应 visual_review 验收项，首次提交由运行时固定图片哈希
             */
            visual_targets?: components["schemas"]["VisualTarget"][];
            /** @description Web 游戏/增量默认桌面与手机全流程；按需求明确选择适用设备和流程 */
            web_coverage?: components["schemas"]["WebCoverage"] | null;
        };
        /** AnimationMarker */
        AnimationMarker: {
            /** Event */
            event: string;
            /** Time Ms */
            time_ms: number;
        };
        /** AnnotationFrame */
        AnnotationFrame: {
            /**
             * Color
             * @default amber
             * @enum {string}
             */
            color?: "amber" | "blue" | "green" | "purple";
            /** Height */
            height: number;
            /** Width */
            width: number;
        };
        /** AppCall */
        AppCall: {
            /** Arguments */
            arguments?: {
                [key: string]: unknown;
            };
            /** Name */
            name: string;
        };
        /** AppDecision */
        AppDecision: {
            /** Approve */
            approve: boolean;
        };
        /** ApplyIn */
        ApplyIn: {
            /** Changes */
            changes: (components["schemas"]["ruojing__canvas_api__ChangeIn"] | components["schemas"]["DslChangeIn"] | components["schemas"]["TuningChange"])[];
            /** Expected Revision */
            expected_revision?: string | null;
            /**
             * Label
             * @default 画布数值同步
             */
            label?: string;
        };
        /** ApplyShield */
        ApplyShield: {
            /** Asset Id */
            asset_id: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** ApproveIn */
        ApproveIn: {
            /** Attempt Id */
            attempt_id: string;
            /** Checks */
            checks: string[];
            /** Expected Revision */
            expected_revision: number;
            /**
             * Notes
             * @default
             */
            notes?: string;
            /** Request Id */
            request_id: string;
            /** Selections */
            selections?: {
                [key: string]: string;
            };
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Version Id */
            version_id: string;
        };
        /** AssemblyIn */
        AssemblyIn: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * Head Fraction
             * @default 0.18
             */
            head_fraction?: number;
            /** Offset */
            offset?: number[];
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Version Id */
            version_id: string;
        };
        /** AssetBudget */
        AssetBudget: {
            /** Maximum */
            maximum: number;
            /** Measured */
            measured: number | null;
            /**
             * Metric
             * @enum {string}
             */
            metric: "triangles" | "materials";
            /**
             * Status
             * @enum {string}
             */
            status: "within" | "over" | "unmeasured";
        };
        /** AssetReference */
        AssetReference: {
            /** File */
            file: string;
            /** Line */
            line: number;
        };
        /** Assist */
        Assist: {
            /** Id */
            id: string;
            /** Value */
            value: number;
        };
        /** AssistIn */
        AssistIn: {
            /**
             * Context
             * @default
             */
            context?: string;
            /** Instruction */
            instruction: string;
            /**
             * Knowledge Enabled
             * @default true
             */
            knowledge_enabled?: boolean;
            /** Model Policy */
            model_policy?: ("fast" | "balanced" | "quality") | null;
            /** Nodes */
            nodes: components["schemas"]["Node"][];
            /** Skill Ids */
            skill_ids?: string[] | null;
        };
        /** AttachmentIn */
        AttachmentIn: {
            /** Effect Usage */
            effect_usage?: string | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "asset" | "file";
            /** Ref */
            ref: string;
        };
        /** AudioCheck */
        AudioCheck: {
            /**
             * Core Step Index
             * @description 主路线中有玩法断言的核心输入，从 0 开始
             */
            core_step_index?: number | null;
            /**
             * Mute Selector
             * @default [data-rj-mute], :root:not(:has([data-rj-mute])) #mute
             */
            mute_selector?: string;
            /**
             * Rearm Steps
             * @description 静音动作后，用正常输入回到可再次执行同一动作的局面，如滑回西岸
             */
            rearm_steps?: components["schemas"]["PlayStep"][];
        };
        /** AuthorPosition */
        AuthorPosition: {
            /** Column */
            column: number;
            /** Line */
            line: number;
            /** Path */
            path: string;
        };
        /** AvatarMeta */
        AvatarMeta: {
            /**
             * Allow Redistribution
             * @default false
             */
            allow_redistribution?: boolean;
            /** Authors */
            authors: string[];
            /**
             * Avatar Permission
             * @default onlyAuthor
             * @enum {string}
             */
            avatar_permission?: "onlyAuthor" | "onlySeparatelyLicensedPerson" | "everyone";
            /**
             * Commercial Usage
             * @default personalNonProfit
             * @enum {string}
             */
            commercial_usage?: "personalNonProfit" | "personalProfit" | "corporation";
            /**
             * Copyright Information
             * @default
             */
            copyright_information?: string;
            /**
             * Modification
             * @default prohibited
             * @enum {string}
             */
            modification?: "prohibited" | "allowModification" | "allowModificationRedistribution";
            /** Name */
            name: string;
            /**
             * Third Party Licenses
             * @default
             */
            third_party_licenses?: string;
        };
        /** AvatarSettingsIn */
        AvatarSettingsIn: {
            avatar_meta: components["schemas"]["AvatarMeta"];
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /**
             * Upgrade
             * @default false
             */
            upgrade?: boolean;
            /** Version Id */
            version_id: string;
        };
        /** BakeMotion */
        BakeMotion: {
            /** Action Name */
            action_name: string;
            adjustment?: components["schemas"]["MotionAdjustment"];
            /**
             * Bake Physics
             * @default true
             */
            bake_physics?: boolean;
            /**
             * Clip Index
             * @default 0
             */
            clip_index?: number;
            /**
             * Export Fbx
             * @default false
             */
            export_fbx?: boolean;
            /**
             * Fps
             * @default 30
             * @enum {integer}
             */
            fps?: 24 | 30 | 60;
            /** Motion Asset Id */
            motion_asset_id: string;
            /** Request Id */
            request_id: string;
            /** Source Asset Id */
            source_asset_id: string;
            /**
             * Source Mode
             * @default vrm
             * @enum {string}
             */
            source_mode?: "working" | "vrm";
            workflow?: components["schemas"]["BakeWorkflow"] | null;
            /** Working Asset Id */
            working_asset_id?: string | null;
            /**
             * Working File
             * @default
             */
            working_file?: string;
        };
        /** BakeWorkflow */
        BakeWorkflow: {
            /** Attempt Id */
            attempt_id?: string | null;
            /** Expected Revision */
            expected_revision: number;
            /** Node Id */
            node_id: string;
            /** Version Id */
            version_id: string;
        };
        /** BalanceFinding */
        BalanceFinding: {
            /** Code */
            code: string;
            /** File */
            file?: string | null;
            /** Line */
            line?: number | null;
            /** Message */
            message: string;
            /**
             * Severity
             * @enum {string}
             */
            severity: "error" | "warning";
        };
        /** BalanceIn */
        BalanceIn: {
            /**
             * Seeds
             * @default 6
             */
            seeds?: number;
        };
        /** BallSpeed */
        BallSpeed: {
            /** Expected Revision */
            expected_revision: string;
            /** Speed */
            speed: number;
        };
        /** BaselineReplacement */
        BaselineReplacement: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: number;
            /** Version Id */
            version_id: string;
        };
        /** BaselineSource */
        BaselineSource: {
            /** Evidence Id */
            evidence_id: string;
            /** Version Id */
            version_id: string;
        };
        /** Binding */
        Binding: {
            /** Anchor */
            anchor: string;
            /** File */
            file: string;
        };
        /** BindingIn */
        BindingIn: {
            /** Binding */
            binding: components["schemas"]["Binding"] | components["schemas"]["DslBindingQuery"] | components["schemas"]["TuningBindingQuery"];
            /**
             * Kind
             * @enum {string}
             */
            kind: "number" | "boolean";
        };
        /** BindingResult */
        BindingResult: {
            /** Binding */
            binding: components["schemas"]["Binding"] | components["schemas"]["DslBinding"] | components["schemas"]["TuningBinding"];
            /** Value */
            value: boolean | number;
        };
        /** BlockoutScene */
        BlockoutScene: {
            /**
             * Name
             * @default
             */
            name?: string;
            /** Slots */
            slots?: components["schemas"]["BlockoutSlot"][];
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
        };
        /**
         * BlockoutSlot
         * @description 白膜场景里的一个灰盒：带语义标签的世界包围盒（米，Y 轴向上）。
         */
        BlockoutSlot: {
            /**
             * Anchor
             * @default floor
             * @enum {string}
             */
            anchor?: "floor" | "wall" | "ceiling" | "free";
            /** Bbox */
            bbox: [
                [
                    number,
                    number,
                    number
                ],
                [
                    number,
                    number,
                    number
                ]
            ];
            /** Check Id */
            check_id?: string | null;
            /** Fittedassetid */
            fittedAssetId?: string | null;
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Replacedwith */
            replacedWith?: string | null;
            /**
             * Role
             * @default scenery
             * @enum {string}
             */
            role?: "scenery" | "player" | "goal" | "hazard" | "interactive";
            /**
             * Rotationy
             * @default 0
             */
            rotationY?: number;
            /**
             * Tag
             * @default
             */
            tag?: string;
        };
        /** BranchComparisonIn */
        BranchComparisonIn: {
            /**
             * Device
             * @default desktop
             * @enum {string}
             */
            device?: "desktop" | "mobile";
            /** Events */
            events: components["schemas"]["RecordedEvent"][];
            /** Expected Revision */
            expected_revision: string;
            /** Fork Index */
            fork_index: number;
            /** Height */
            height?: number | null;
            replacement: components["schemas"]["RecordedEvent"];
            /**
             * Seed
             * @default 123
             */
            seed?: number;
            /** Width */
            width?: number | null;
        };
        /** BuildIn */
        BuildIn: {
            /**
             * Action
             * @enum {string}
             */
            action: "detect" | "open" | "validate" | "run" | "export";
            /** Target */
            target?: string | null;
        };
        /** Calibration */
        Calibration: {
            /** Action Holds */
            action_holds?: {
                [key: string]: number[];
            } | null;
            /** Actions */
            actions: {
                [key: string]: number;
            };
            /** Consent */
            consent: boolean;
            /** Expected Revision */
            expected_revision: string;
            /** Gaps */
            gaps: number[];
            /** Holds */
            holds: number[];
            /** Repeats */
            repeats: number;
            /** Sample Id */
            sample_id: string;
        };
        /** CallResolution */
        CallResolution: {
            /**
             * Decision
             * @enum {string}
             */
            decision: "retry" | "skip" | "answer" | "reconnect" | "allow_run" | "revise";
            /** Key */
            key: string;
            /** Session Id */
            session_id: string;
            /**
             * Value
             * @default
             */
            value?: string;
        };
        /** CandidateAction */
        CandidateAction: {
            /** Expected Version */
            expected_version: number;
        };
        /** CandidateInput */
        CandidateInput: {
            /** Expected Version */
            expected_version?: number | null;
            skill: components["schemas"]["WorkspaceSkillInput"];
            /** Target Id */
            target_id?: string | null;
        };
        /** CanvasApplyResult */
        CanvasApplyResult: {
            /** Files */
            files: string[];
            /** Preview Error */
            preview_error?: string | null;
            /** Results */
            results: components["schemas"]["CanvasWriteResult"][];
            /** Version Id */
            version_id: string | null;
        };
        /** CanvasBalanceReport */
        CanvasBalanceReport: {
            /** Diagnostics */
            diagnostics: components["schemas"]["BalanceFinding"][];
            /** Ranges */
            ranges: {
                [key: string]: components["schemas"]["ObservedRange"];
            };
            /** Seeds */
            seeds: number;
            /** Settled Seconds */
            settled_seconds: number[];
            /** Source Revision */
            source_revision: string;
            /**
             * Stale
             * @default false
             */
            stale?: boolean;
            /** Strategies */
            strategies: {
                [key: string]: components["schemas"]["StrategyCounts"];
            };
            /** Truncated */
            truncated: boolean;
        };
        /** CanvasDoc */
        CanvasDoc: {
            /** Edges */
            edges?: components["schemas"]["Edge"][];
            /** Game Source Revision */
            game_source_revision?: string | null;
            /** Nodes */
            nodes?: components["schemas"]["Node"][];
            /** Removed */
            removed?: components["schemas"]["Removed"][];
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
            viewport?: components["schemas"]["Viewport"] | null;
        };
        /** CanvasEntityMap */
        CanvasEntityMap: {
            /** By Node */
            by_node: {
                [key: string]: string[];
            };
            /** Engine */
            engine: string;
            /** Entities */
            entities: components["schemas"]["EntityTraceEntry"][];
            /** Source Revision */
            source_revision: string;
        };
        /** CanvasPlaytestIn */
        CanvasPlaytestIn: {
            /**
             * Action
             * @default replay
             * @enum {string}
             */
            action?: "replay" | "rules";
            /** Expected Revision */
            expected_revision: string;
            /** Game Revision */
            game_revision: string;
        };
        /**
         * CanvasPreset
         * @description 插件提供的画布节点模板；只声明能力与默认数据，不执行插件代码。
         */
        CanvasPreset: {
            /** Data */
            data?: {
                [key: string]: unknown;
            };
            /**
             * Description
             * @default
             */
            description?: string;
            /** Group */
            group?: string | null;
            /**
             * Kind
             * @default rule
             * @enum {string}
             */
            kind?: "rule" | "params" | "entity" | "level";
            /** Model */
            model?: string | null;
            /** Name */
            name: string;
            /** Role */
            role?: string | null;
            /** Skill Ids */
            skill_ids?: string[];
            /** Skill Names */
            skill_names?: string[];
            /** Tools */
            tools?: string[];
        };
        /** CanvasRunIn */
        CanvasRunIn: {
            /** Expected Revision */
            expected_revision?: string | null;
            /**
             * Knowledge Enabled
             * @default true
             */
            knowledge_enabled?: boolean;
            /** Node Ids */
            node_ids?: string[];
            /**
             * Prompt
             * @default
             */
            prompt?: string;
            /** Quality */
            quality?: ("low" | "medium" | "high" | "very_high" | "maximum" | "ultra") | null;
            /** Request Id */
            request_id?: string | null;
            /**
             * Review Plan
             * @default false
             */
            review_plan?: boolean;
            /** Skill Ids */
            skill_ids?: string[] | null;
            /** Team Id */
            team_id?: string | null;
        };
        /** CanvasSaveResult */
        CanvasSaveResult: {
            /** Revision */
            revision: string;
        };
        /** CanvasSnapshot */
        CanvasSnapshot: {
            doc: components["schemas"]["CanvasDoc"] | null;
            /** Revision */
            revision: string | null;
        };
        /** CanvasWriteResult */
        CanvasWriteResult: {
            /** Anchor */
            anchor?: string | null;
            /** Binding */
            binding?: components["schemas"]["DslBinding"] | components["schemas"]["TuningBinding"] | null;
            /** Error */
            error?: string | null;
            /** Id */
            id: string;
            /** Ok */
            ok: boolean;
        };
        /** CapabilityCheck */
        CapabilityCheck: {
            /**
             * Fallback
             * @default
             */
            fallback?: string;
            /** Id */
            id: string;
            /** Label */
            label: string;
            /**
             * Message
             * @default
             */
            message?: string;
            /** Reason */
            reason?: ("configuration" | "disabled" | "route" | "expert" | "workspace" | "runtime") | null;
            /** Required */
            required: boolean;
            /**
             * Settings Section
             * @enum {string}
             */
            settings_section: "image" | "model3d" | "game_audio" | "tts" | "video" | "engines" | "extensions";
            /** Source */
            source: string;
            /** Source Id */
            source_id?: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "ready" | "fallback" | "blocked";
        };
        /** CaptureIn */
        CaptureIn: {
            /**
             * Device
             * @default desktop
             * @enum {string}
             */
            device?: "desktop" | "mobile";
            /** Expected Revision */
            expected_revision: string;
        };
        /** Checkout */
        Checkout: {
            /** Expected Price Cents */
            expected_price_cents: number;
            /** Product Id */
            product_id: string;
        };
        /** CitationCheckIn */
        CitationCheckIn: {
            /** Expected Version */
            expected_version: number;
        };
        /** CloudModelChoice */
        CloudModelChoice: {
            /** Model */
            model: string;
        };
        /** CloudSelection */
        CloudSelection: {
            /** Active */
            active: boolean;
        };
        /** CloudStatus */
        CloudStatus: {
            /**
             * Active
             * @default false
             */
            active?: boolean;
            /** Enabled */
            enabled: boolean;
            /**
             * Model
             * @default
             */
            model?: string;
            /** Offers */
            offers?: components["schemas"]["ModelOffer"][];
            /**
             * Signed In
             * @default false
             */
            signed_in?: boolean;
            /**
             * Username
             * @default
             */
            username?: string;
            /**
             * Vision Model
             * @default
             */
            vision_model?: string;
        };
        /** CohortMember */
        CohortMember: {
            /** Actions */
            actions: string[];
            /** Change */
            change: string;
            /** Changed Step */
            changed_step: number | null;
            /** Events */
            events: {
                [key: string]: "lost" | "won" | "idle" | "loop";
            };
            /** Frame Url */
            frame_url: string | null;
            /** Id */
            id: string;
            /** Metric */
            metric: string | null;
            /** Name */
            name: string;
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "won" | "lost" | "open" | "excluded";
            /** Phase */
            phase: string | null;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
            /**
             * Role
             * @enum {string}
             */
            role: "reference" | "novice" | "explorer" | "cautious" | "bold";
            /** Score */
            score: number | null;
            /** Seed */
            seed: number;
        };
        /** CohortPoint */
        CohortPoint: {
            /** Idle */
            idle: number;
            /** Loop */
            loop: number;
            /** Lost */
            lost: number;
            /** Reached */
            reached: number;
            /** Step */
            step: number;
            /** Won */
            won: number;
        };
        /** CohortRequest */
        CohortRequest: {
            /** Expected Revision */
            expected_revision: string;
            /**
             * Rounds
             * @default 1
             */
            rounds?: number;
            /** Route Id */
            route_id?: string | null;
        };
        /** CohortResult */
        CohortResult: {
            /** Advice */
            advice: string;
            /** Curve */
            curve: components["schemas"]["CohortPoint"][];
            /** Device */
            device: string;
            /** Hotspot */
            hotspot: number | null;
            /** Members */
            members: components["schemas"]["CohortMember"][];
            /** Revision */
            revision: string;
            /** Rounds */
            rounds: number;
            /** Route Id */
            route_id: string;
            /** Source Name */
            source_name: string;
            /** Warnings */
            warnings: string[];
        };
        /** CollectionSummary */
        CollectionSummary: {
            /** Count */
            count: number;
            /** Nearest */
            nearest: components["schemas"]["RelativeTarget"][];
            /** States */
            states: {
                [key: string]: number;
            };
        };
        /** CommentIn */
        CommentIn: {
            /** Content */
            content: string;
        };
        /** ComparisonProof */
        ComparisonProof: {
            pair: components["schemas"]["TrialPair"];
            /** Ticket */
            ticket: string;
        };
        /** CompiledContract */
        CompiledContract: {
            contract: components["schemas"]["GameContract"];
            evaluation: components["schemas"]["ContractEvaluation"];
        };
        /** CompileIn */
        CompileIn: {
            /** Expected Revision */
            expected_revision?: string | null;
            /** Node Ids */
            node_ids?: string[];
        };
        /** ComponentFile */
        ComponentFile: {
            /** Content */
            content: string;
            /** Path */
            path: string;
        };
        /**
         * ComponentParam
         * @description A configurable mount option. Dotted keys set nested fields, e.g. player.name.
         */
        ComponentParam: {
            default?: components["schemas"]["JsonValue"];
            /**
             * Hint
             * @default
             */
            hint?: string;
            /** Key */
            key: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "text" | "number" | "boolean" | "color" | "image" | "json";
            /** Label */
            label: string;
            /** Max */
            max?: number | null;
            /** Min */
            min?: number | null;
        };
        /**
         * ComponentPreview
         * @description How to mount a UI component on its own: entry module, exported mount function and default size.
         */
        ComponentPreview: {
            /** Entry */
            entry: string;
            /**
             * Fit
             * @default scale
             * @enum {string}
             */
            fit?: "scale" | "stretch";
            /**
             * Height
             * @default 667
             */
            height?: number;
            /** Mount */
            mount: string;
            /** Params */
            params?: components["schemas"]["ComponentParam"][];
            /** Stylesheets */
            stylesheets?: string[];
            /**
             * Width
             * @default 375
             */
            width?: number;
        };
        /** ComponentPreviewIn */
        ComponentPreviewIn: {
            /** Height */
            height?: number | null;
            /** Params */
            params?: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Width */
            width?: number | null;
        };
        /** ComposeEffectIn */
        ComposeEffectIn: {
            composition?: components["schemas"]["EffectComposition"] | null;
            /** Model Policy */
            model_policy?: ("fast" | "balanced" | "quality") | null;
            /** Prompt */
            prompt: string;
        };
        /** ComputerUseCatalog */
        ComputerUseCatalog: {
            /** Blender Enabled */
            blender_enabled: boolean;
            /** Servers */
            servers: components["schemas"]["ComputerUseServer"][];
        };
        /** ComputerUseServer */
        ComputerUseServer: {
            /** Description */
            description: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
        };
        /** ConnectionReady */
        ConnectionReady: {
            /** Cursor */
            cursor: number;
            /** Instance */
            instance: string;
            /** Refresh */
            refresh: ("initial" | "instance_changed" | "cursor_expired") | null;
            /**
             * Type
             * @constant
             */
            type: "connection.ready";
        };
        /** ConsoleIn */
        ConsoleIn: {
            /**
             * Level
             * @default log
             * @enum {string}
             */
            level?: "log" | "warn" | "error";
            /**
             * Line
             * @default 0
             */
            line?: number;
            /**
             * Message
             * @default
             */
            message?: string;
            /**
             * Source
             * @default
             */
            source?: string;
        };
        /** ContextPreview */
        ContextPreview: {
            /**
             * Knowledge Enabled
             * @default true
             */
            knowledge_enabled?: boolean;
            /** Project Id */
            project_id?: string | null;
            /** Prompt */
            prompt: string;
        };
        /** ContractEvaluation */
        ContractEvaluation: {
            /** Contract Hash */
            contract_hash: string;
            /** Deliverable */
            deliverable: boolean;
            /** Red Queue */
            red_queue: components["schemas"]["RedQueueGroup"][];
            /** Source Revision */
            source_revision: string;
            /** Statuses */
            statuses: components["schemas"]["ContractItemStatus"][];
        };
        /** ContractItem */
        ContractItem: {
            /**
             * Category
             * @enum {string}
             */
            category: "ending" | "mechanic" | "hard_fail" | "tuning" | "experience" | "visual";
            /** Description */
            description: string;
            /** Expected */
            expected?: {
                [key: string]: unknown;
            } | null;
            /** Id */
            id: string;
            /** Owner Role */
            owner_role: string;
            /**
             * Required
             * @default true
             */
            required?: boolean;
            /** Source Node Ids */
            source_node_ids: string[];
            /** Target */
            target?: string | null;
            /** Title */
            title: string;
            /**
             * Verification
             * @enum {string}
             */
            verification: "state_assertion" | "bot_stats" | "visual_rubric" | "human_review";
        };
        /** ContractItemStatus */
        ContractItemStatus: {
            /** Detail */
            detail: string;
            /** Evidence Source */
            evidence_source: ("canvas-drift.json" | "canvas-experience.json") | null;
            /** Item Id */
            item_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "passed" | "failed" | "unverified" | "stale";
        };
        /** ContractState */
        ContractState: {
            contract: components["schemas"]["GameContract"] | null;
            evaluation: components["schemas"]["ContractEvaluation"] | null;
            /** Source Revision */
            source_revision: string;
        };
        /** CoPlayAdopt */
        CoPlayAdopt: {
            /**
             * Device
             * @default desktop
             * @enum {string}
             */
            device?: "desktop" | "mobile";
            /** Events */
            events: components["schemas"]["RecordedEvent"][];
            /** Expected Revision */
            expected_revision: string;
            /** Height */
            height?: number | null;
            /** Observed */
            observed: string | boolean | number;
            /** Parameter Id */
            parameter_id: string;
            /** Path */
            path: string;
            /** Seed */
            seed: number;
            /** Value */
            value: number;
            /** Width */
            width?: number | null;
        };
        /** CoPlayRequest */
        CoPlayRequest: {
            /** Expected Revision */
            expected_revision: string;
            /** Parameter Id */
            parameter_id: string;
        };
        /** CoPlayVariants */
        CoPlayVariants: {
            /** Guard Count */
            guard_count: number;
            parameter: components["schemas"]["TuningParameter"];
            /** Revision */
            revision: string;
            /** Versions */
            versions: components["schemas"]["CoPlayVersion"][];
        };
        /** CoPlayVersion */
        CoPlayVersion: {
            /** Url */
            url: string;
            /** Value */
            value: number;
        };
        /** CoverChoice */
        CoverChoice: {
            /** File */
            file: string;
            /** Source Id */
            source_id: string;
        };
        /** CreateChat */
        CreateChat: {
            /** Source Id */
            source_id?: string | null;
        };
        /** CreateIn */
        CreateIn: {
            avatar_meta?: components["schemas"]["AvatarMeta"] | null;
            /** Brief */
            brief: string;
            /**
             * Candidate Count
             * @default 2
             */
            candidate_count?: number;
            /**
             * Delivery
             * @default glb
             * @enum {string}
             */
            delivery?: "glb" | "vrm";
            /** Expected Canvas Revision */
            expected_canvas_revision?: string | null;
            /**
             * Height M
             * @default 1.7
             */
            height_m?: number;
            /**
             * Provider
             * @default
             * @enum {string}
             */
            provider?: "" | "tripo" | "meshy" | "hunyuan3d_local";
            /** Reference Asset Id */
            reference_asset_id?: string | null;
            /** Request Id */
            request_id: string;
            /**
             * Route
             * @default refined
             * @enum {string}
             */
            route?: "refined" | "quick" | "free";
            /** Source Model Id */
            source_model_id?: string | null;
        };
        /** CreateRoom */
        CreateRoom: {
            /**
             * Capacity
             * @default 4
             */
            capacity?: number;
        };
        /** CreationCapabilityInput */
        CreationCapabilityInput: {
            /** Engine */
            engine: string;
            /** Expert Roles */
            expert_roles?: string[] | null;
            generation_options?: components["schemas"]["GenerationOptions"] | null;
            /**
             * Mode
             * @default team
             * @enum {string}
             */
            mode?: "agent" | "auto" | "team" | "expert";
            /** Production Route */
            production_route?: ("auto" | "engine" | "html" | "blender") | null;
            /** Project Id */
            project_id?: string | null;
            /** Role */
            role?: string | null;
            /**
             * Runtime
             * @default native
             * @enum {string}
             */
            runtime?: "native" | "codex" | "claude_code" | "jiuwenswarm" | "deepseek_harness";
            /** Skill Ids */
            skill_ids?: string[] | null;
            /** Team Id */
            team_id?: string | null;
            /**
             * Workflow
             * @default auto
             * @enum {string}
             */
            workflow?: "auto" | "direct" | "default" | "custom";
            /** Workflow Steps */
            workflow_steps?: ("design" | "model" | "viewer" | "audio")[];
        };
        /** CreativeChoice */
        CreativeChoice: {
            /** Expected Revision */
            expected_revision: string;
            /** Fingerprint */
            fingerprint: string;
            /**
             * Idea Id
             * @enum {string}
             */
            idea_id: "rewind" | "switch" | "cargo";
        };
        /** CreativeCreate */
        CreativeCreate: {
            /** Expected Revision */
            expected_revision: string;
            /** Fingerprint */
            fingerprint: string;
            /**
             * Idea Id
             * @enum {string}
             */
            idea_id: "rewind" | "switch" | "cargo";
            /** Request Id */
            request_id: string;
        };
        /** CreativeCue */
        CreativeCue: {
            /** Detail */
            detail: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "lost" | "loop" | "idle" | "gain";
            route: components["schemas"]["WorldRoute"];
            /** Step */
            step: number;
        };
        /** CreativeDeck */
        CreativeDeck: {
            /** Fingerprint */
            fingerprint: string;
            /** Ideas */
            ideas: components["schemas"]["CreativeIdea"][];
            /** Revision */
            revision: string;
            /** Warnings */
            warnings: string[];
        };
        /** CreativeIdea */
        CreativeIdea: {
            brief: components["schemas"]["ValidationBrief"];
            /** Controls */
            controls: string;
            cue: components["schemas"]["CreativeCue"] | null;
            /**
             * Id
             * @enum {string}
             */
            id: "rewind" | "switch" | "cargo";
            /** Title */
            title: string;
            /** Transfer */
            transfer: string;
        };
        /** CreativePreview */
        CreativePreview: {
            /** Url */
            url: string;
        };
        /** Credentials */
        Credentials: {
            /** Name */
            name: string;
            /**
             * Password
             * Format: password
             */
            password: string;
        };
        /** Criterion */
        Criterion: {
            /** Description */
            description: string;
            /** @description 仅 playtest 可选；固定各设备 play_game 的 expect，criterion_id 取本项 id */
            expect?: components["schemas"]["PlayAssertion"] | null;
            /**
             * Field
             * @description asset_refs_valid 的资源路径字段，如 slots.*.path，* 展开非空数组或对象；资源相对工程根目录
             */
            field?: string | null;
            /** Id */
            id: string;
            /**
             * Keys
             * @description json_keys 必需的顶层键
             */
            keys?: string[] | null;
            /**
             * Method
             * @enum {string}
             */
            method: "engine_validate" | "engine_run" | "simulate" | "playtest" | "visual_review" | "source_review" | "human_review" | "json_valid" | "json_keys" | "asset_refs_valid";
            /**
             * Path
             * @description 三种 JSON 文件检查的工程相对路径，用 / 分隔
             */
            path?: string | null;
            /**
             * Procedure
             * @description 具体检查步骤和可观察的预期结果
             */
            procedure: string;
            /**
             * Regression
             * @description 是否为本次修改必须保留的已有行为
             * @default false
             */
            regression?: boolean;
            /**
             * Required
             * @default true
             */
            required?: boolean;
        };
        /** Customization */
        Customization: {
            /**
             * Default Value
             * @default
             */
            default_value?: string;
            /**
             * Description
             * @default
             */
            description?: string;
            /** Key */
            key: string;
            /** Label */
            label: string;
        };
        /** DeleteVersion */
        DeleteVersion: {
            /** Asset Id */
            asset_id: string;
            /**
             * Confirm
             * @constant
             */
            confirm: true;
            /** Market Url */
            market_url: string;
            /** Version */
            version: string;
        };
        /** DesignInsight */
        DesignInsight: {
            /** Boundary */
            boundary: string;
            /** Change */
            change: string;
            /** Context */
            context: string;
            /** Contrasting Projects */
            contrasting_projects: number;
            /** Created At */
            created_at: string;
            /** Finding */
            finding: string;
            /** Human */
            human: boolean;
            /** Id */
            id: string;
            /** Local */
            local: boolean;
            /** Missing */
            missing: boolean;
            /** Problem */
            problem: string;
            /** Replay */
            replay: string;
            /** Revision */
            revision: string;
            /**
             * Shared
             * @default false
             */
            shared?: boolean;
            /** Supporting Projects */
            supporting_projects: number;
            /** Updates */
            updates: number;
            /**
             * Verdict
             * @enum {string}
             */
            verdict: "helped" | "neutral" | "hurt" | "unclear";
        };
        /** DesignNotebook */
        DesignNotebook: {
            /** Feedback */
            feedback: components["schemas"]["ExperimentFeedback"][];
            /** Notes */
            notes: components["schemas"]["DesignInsight"][];
            /** Revision */
            revision: string;
            /** Routes */
            routes: components["schemas"]["TrialRoute"][];
            /** Versions */
            versions: components["schemas"]["TrialVersion"][];
            /** Warnings */
            warnings: string[];
        };
        /** DesignPackageIn */
        DesignPackageIn: {
            /** Expected Revision */
            expected_revision: string;
            /** Game Id */
            game_id: string;
            /** Node Ids */
            node_ids: string[];
            /** Prompt */
            prompt: string;
        };
        /** DevelopmentFilm */
        DevelopmentFilm: {
            /** Chapters */
            chapters: components["schemas"]["FilmChapter"][];
            /** Diagnostics */
            diagnostics: components["schemas"]["FilmFinding"][];
            /** Project */
            project: string;
            /** Revision */
            revision: string;
            /** Versions */
            versions: number;
            /** Warnings */
            warnings: string[];
        };
        /** DeviceReview */
        DeviceReview: {
            /** Device */
            device: string;
            /** Passed */
            passed: boolean;
            /** Preview Id */
            preview_id: string;
            /** Revision */
            revision: string;
            /** Steps */
            steps: string;
        };
        /** DirectorChange */
        DirectorChange: {
            /** Expected Revision */
            expected_revision: string;
            policy: components["schemas"]["DirectorPolicy"];
        };
        /** DirectorInfo */
        DirectorInfo: {
            installed: components["schemas"]["DirectorPolicy"] | null;
            /** Revision */
            revision: string;
        };
        /** DirectorPolicy */
        DirectorPolicy: {
            /** Aid Causes */
            aid_causes?: ("clarity" | "strategy" | "execution")[];
            /**
             * Aid Delay
             * @default 0
             */
            aid_delay?: number;
            assist?: components["schemas"]["Assist"] | null;
            hints: components["schemas"]["Hints"];
            /** Pace */
            pace: number;
            /** Signals */
            signals?: {
                [key: string]: number;
            };
            /**
             * Source
             * @enum {string}
             */
            source: "event" | "inspect";
            /** Threshold */
            threshold: number;
        };
        /** DiscussionRequest */
        DiscussionRequest: {
            /**
             * Action
             * @enum {string}
             */
            action: "chat" | "design" | "handoff";
            /** Earlier Questions */
            earlier_questions?: string[];
            /** Expert Roles */
            expert_roles?: string[];
            /** History */
            history?: components["schemas"]["DiscussionTurn"][];
            /**
             * Mode
             * @default agent
             * @enum {string}
             */
            mode?: "agent" | "auto" | "team" | "expert";
            /**
             * Prompt
             * @default
             */
            prompt?: string;
        };
        /** DiscussionTurn */
        DiscussionTurn: {
            /** Answer */
            answer: string;
            /** Question */
            question: string;
        };
        /** DistillInput */
        DistillInput: {
            /** Run Id */
            run_id: string;
        };
        /** DraftCreate */
        DraftCreate: {
            /** Artifact */
            artifact?: {
                [key: string]: unknown;
            } | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "skill" | "expert" | "plugin";
        };
        /** DraftFromProject */
        DraftFromProject: {
            /**
             * Focus
             * @default
             */
            focus?: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "skill" | "expert" | "plugin";
            /**
             * Name
             * @default
             */
            name?: string;
            /** Project Id */
            project_id: string;
            /** Request Id */
            request_id: string;
        };
        /** DraftGenerate */
        DraftGenerate: {
            /** Expected Version */
            expected_version: number;
            /** Prompt */
            prompt: string;
            /** Request Id */
            request_id: string;
        };
        /** DraftRestore */
        DraftRestore: {
            /** Expected Version */
            expected_version: number;
            /** Revision */
            revision: number;
        };
        /** DraftSave */
        DraftSave: {
            /** Artifact */
            artifact: {
                [key: string]: unknown;
            };
            /** Expected Version */
            expected_version: number;
        };
        /** DraftTrial */
        DraftTrial: {
            /**
             * Engine
             * @default web
             */
            engine?: string;
            /** Expected Version */
            expected_version: number;
            /** Prompt */
            prompt: string;
            /** Request Id */
            request_id: string;
            /**
             * Shared Mcps
             * @default false
             */
            shared_mcps?: boolean;
        };
        /** DraftVersion */
        DraftVersion: {
            /** Expected Version */
            expected_version: number;
        };
        /** DriftItem */
        DriftItem: {
            /** Designed */
            designed: number | string;
            /** Field */
            field: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "numeric_drift" | "ending_reachability";
            /** Node Id */
            node_id: string | null;
            /** Node Title */
            node_title: string;
            /** Observed */
            observed: components["schemas"]["DriftRange"] | number;
            /**
             * Status
             * @enum {string}
             */
            status: "drifted" | "unreachable" | "unchanged" | "aligned";
            /** Summary */
            summary: string;
        };
        /** DriftRange */
        DriftRange: {
            /** Max */
            max: number;
            /** Min */
            min: number;
        };
        /** DriftReport */
        DriftReport: {
            /** Id */
            id: string;
            /** Items */
            items: components["schemas"]["DriftItem"][];
            /** Observed Endings */
            observed_endings: {
                [key: string]: number;
            };
            /** Observed Entity Properties */
            observed_entity_properties: {
                [key: string]: components["schemas"]["DriftRange"];
            };
            /** Observed States */
            observed_states: {
                [key: string]: components["schemas"]["DriftRange"];
            };
            persona: components["schemas"]["ExperiencePersona"] | null;
            /** Runs */
            runs: number;
            /** Seconds */
            seconds: number;
            /** Seed */
            seed: number;
            /** Source Revision */
            source_revision: string;
            summary: components["schemas"]["DriftSummary"];
            /** Total Episodes */
            total_episodes: number;
        };
        /** DriftRunIn */
        DriftRunIn: {
            /** Expected Source Revision */
            expected_source_revision: string;
            persona?: components["schemas"]["ExperiencePersona"] | null;
            /**
             * Runs
             * @default 6
             */
            runs?: number;
            /**
             * Seconds
             * @default 30
             */
            seconds?: number;
            /**
             * Seed
             * @default 1
             */
            seed?: number;
        };
        /** DriftState */
        DriftState: {
            report: components["schemas"]["DriftReport"] | null;
            /** Source Revision */
            source_revision: string;
        };
        /** DriftSummary */
        DriftSummary: {
            /** Aligned Count */
            aligned_count: number;
            /** Drifted Count */
            drifted_count: number;
            /** Unchanged Count */
            unchanged_count: number;
            /** Unreachable Count */
            unreachable_count: number;
        };
        /** DslBinding */
        DslBinding: {
            /** Expected */
            expected: number;
            /** File */
            file: string;
            /** Target */
            target: string;
        };
        /** DslBindingQuery */
        DslBindingQuery: {
            /** Expected */
            expected?: number | null;
            /** File */
            file: string;
            /** Target */
            target: string;
        };
        /** DslChangeIn */
        DslChangeIn: {
            /** Expected */
            expected: number;
            /** File */
            file: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @constant
             */
            kind: "number";
            /** Target */
            target: string;
            /** Value */
            value: number;
        };
        /** DurationStats */
        DurationStats: {
            /** Avg Seconds */
            avg_seconds: number | null;
            /** Count */
            count: number;
            /** P50 Seconds */
            p50_seconds: number | null;
            /** P90 Seconds */
            p90_seconds: number | null;
        };
        /** Edge */
        Edge: {
            /** From */
            from: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @default legacy
             * @enum {string}
             */
            kind?: "legacy" | "influence" | "dependency";
            /** Points */
            points?: components["schemas"]["RoutePoint"][];
            /** To */
            to: string;
        };
        /** EditCopyIn */
        EditCopyIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Tool */
            tool?: ("blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other") | null;
            /** Version Id */
            version_id: string;
        };
        /** EditExperiment */
        EditExperiment: {
            /**
             * Action
             * @enum {string}
             */
            action: "share" | "private" | "remove";
            /** Expected Revision */
            expected_revision: string;
            /** Id */
            id: string;
            /** Updates */
            updates: number;
        };
        /** EffectComposition */
        EffectComposition: {
            /**
             * Dimension
             * @default 2d
             * @enum {string}
             */
            dimension?: "2d" | "3d";
            /**
             * Duration
             * @default 2
             */
            duration?: number;
            /** Layers */
            layers?: components["schemas"]["EffectLayer"][];
            /**
             * Loop
             * @default false
             */
            loop?: boolean;
            /** Name */
            name: string;
            /**
             * Style
             * @default smooth
             * @enum {string}
             */
            style?: "pixel" | "smooth";
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
        };
        /** EffectLayer */
        EffectLayer: {
            /**
             * Blend
             * @default add
             * @enum {string}
             */
            blend?: "add" | "normal";
            /**
             * Color
             * @default #c69bff
             */
            color?: string;
            /**
             * Count
             * @default 32
             */
            count?: number;
            /**
             * Direction
             * @default -90
             */
            direction?: number;
            /**
             * Duration
             * @default 1.5
             */
            duration?: number;
            /**
             * Emission
             * @default burst
             * @enum {string}
             */
            emission?: "burst" | "continuous";
            /**
             * Enabled
             * @default true
             */
            enabled?: boolean;
            /**
             * End Color
             * @default #ffcde9
             */
            end_color?: string;
            /**
             * End Size
             * @default 0
             */
            end_size?: number;
            /**
             * Gravity
             * @default 20
             */
            gravity?: number;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /**
             * Opacity
             * @default 0.9
             */
            opacity?: number;
            /**
             * Rotation
             * @default 0
             */
            rotation?: number;
            /**
             * Size
             * @default 5
             */
            size?: number;
            /**
             * Speed
             * @default 70
             */
            speed?: number;
            /**
             * Spread
             * @default 360
             */
            spread?: number;
            /**
             * Start
             * @default 0
             */
            start?: number;
            /**
             * Type
             * @enum {string}
             */
            type: "particles" | "ring" | "glow" | "arc" | "lightning";
            /**
             * X
             * @default 0
             */
            x?: number;
            /**
             * Y
             * @default 0
             */
            y?: number;
            /**
             * Z
             * @default 0
             */
            z?: number;
        };
        /** EffectOptions */
        EffectOptions: {
            /**
             * Mirror
             * @default false
             */
            mirror?: boolean;
            /**
             * Palette
             * @default original
             * @enum {string}
             */
            palette?: "original" | "violet" | "frost" | "gold";
            /**
             * Seed
             * @default 4
             */
            seed?: number;
            /**
             * Speed
             * @default 1
             * @enum {unknown}
             */
            speed?: 0.5 | 1 | 1.5 | 2;
        };
        /** EffectPreset */
        EffectPreset: {
            /** Description */
            description: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "pixel" | "2d" | "3d";
            /** Loop */
            loop: boolean;
            /** Name */
            name: string;
        };
        /** EntityTraceEntry */
        EntityTraceEntry: {
            /** Entity Type */
            entity_type: string;
            /** Node Ids */
            node_ids: string[];
            /** Sources */
            sources: components["schemas"]["SourceLocation"][];
        };
        /** EvaluationInput */
        EvaluationInput: {
            /** Expected Version */
            expected_version: number;
            /**
             * Max Requests
             * @default 12
             */
            max_requests?: number;
            /**
             * Max Run Tokens
             * @default 80000
             */
            max_run_tokens?: number;
            /**
             * Repeat
             * @default 1
             */
            repeat?: number;
            /**
             * Timeout
             * @default 180
             */
            timeout?: number;
        };
        /** EventFrame */
        EventFrame: {
            /** Agent */
            agent: string | null;
            /** Data */
            data: {
                [key: string]: unknown;
            };
            /** Project Id */
            project_id: string;
            /** Run Id */
            run_id: string | null;
            /** Seq */
            seq: number;
            /** Task Id */
            task_id: string | null;
            /** Ts */
            ts: string;
            /** Type */
            type: string;
        };
        /** EvidenceFrame */
        EvidenceFrame: {
            /** Elapsed Ms */
            elapsed_ms: number;
            /** Label */
            label: string;
            /** Sha256 */
            sha256: string;
            /** Url */
            url: string;
        };
        /** EvolutionApply */
        EvolutionApply: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** EvolutionRequest */
        EvolutionRequest: {
            /** Expected Revision */
            expected_revision: string;
            /**
             * Goal
             * @default auto
             * @enum {string}
             */
            goal?: "auto" | "win" | "score";
            /** Parameter Id */
            parameter_id?: string | null;
            /** Route Id */
            route_id?: string | null;
        };
        /** EvolutionResult */
        EvolutionResult: {
            /** Actions */
            actions: string[];
            /** Best Index */
            best_index: number | null;
            /** Detail */
            detail: string;
            /** Device */
            device: string;
            /**
             * Goal
             * @enum {string}
             */
            goal: "win" | "score";
            /** Guard Name */
            guard_name: string | null;
            /** Metric */
            metric: string | null;
            parameter: components["schemas"]["TuningParameter"];
            /** Rationale */
            rationale: string;
            /** Revision */
            revision: string;
            /** Seed */
            seed: number;
            /** Source Name */
            source_name: string;
            /**
             * Status
             * @enum {string}
             */
            status: "confirmed" | "not_found" | "unstable" | "regression";
            /** Trials */
            trials: components["schemas"]["EvolutionTrial"][];
        };
        /** EvolutionTrial */
        EvolutionTrial: {
            /** Frame Url */
            frame_url: string | null;
            /** Id */
            id: string;
            /** Phase */
            phase: string | null;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
            /**
             * Role
             * @enum {string}
             */
            role: "original" | "candidate" | "control_replay" | "replay" | "guard_before" | "guard_after";
            /** Score */
            score: number | null;
            /** Value */
            value: number;
        };
        /** ExamplePreview */
        ExamplePreview: {
            /** Fingerprint */
            fingerprint: string;
            tuning: components["schemas"]["GameTuning"];
            /** Url */
            url: string;
        };
        /**
         * Exec
         * @description 节点的执行意图；只有显式填写时才影响编译出的任务。
         */
        Exec: {
            /**
             * Approval
             * @default false
             */
            approval?: boolean;
            /** Group */
            group?: string | null;
            /**
             * Max Stage Tokens
             * @default 0
             */
            max_stage_tokens?: number;
            /** Model */
            model?: string | null;
            /**
             * Retries
             * @default 0
             */
            retries?: number;
            /**
             * Review After
             * @default false
             */
            review_after?: boolean;
            /** Role */
            role?: string | null;
            /** Skill Ids */
            skill_ids?: string[];
            /** Tools */
            tools?: string[];
        };
        /** Expectation */
        Expectation: {
            /**
             * Area
             * @enum {string}
             */
            area: "start" | "controls" | "progress" | "ending" | "restart" | "layout" | "feedback";
            /**
             * Check Id
             * @description 设计契约硬性失败条件引用的断言 ID
             */
            check_id?: string | null;
            /**
             * Criterion Id
             * @description 对应固定验收清单的 playtest 项 id
             */
            criterion_id?: string | null;
            /**
             * Operator
             * @default equals
             * @enum {string}
             */
            operator?: "equals" | "not_equals" | "greater_than" | "less_than" | "contains" | "changed" | "unchanged";
            /**
             * Path
             * @description state 的点分隔字段，或 event 的已确认事件名；text 忽略此字段
             * @default phase
             */
            path?: string;
            /**
             * Source
             * @default state
             * @enum {string}
             */
            source?: "state" | "text" | "event";
            /**
             * Tolerance
             * @description 录制的数值状态允许的绝对偏差，包含两端，不适用于固定验收项
             */
            tolerance?: number | null;
            /** Value */
            value?: string | number | boolean | null;
            /**
             * Win Guard
             * @description 自动获胜锁在同一步复核胜负和所列结算阶段，空对象仍要求明确获胜
             */
            win_guard?: {
                [key: string]: string;
            } | null;
        };
        /** ExperienceEpisode */
        ExperienceEpisode: {
            /** Elapsed */
            elapsed: number;
            /** Firstdeath */
            firstDeath?: number | null;
            /** Firstreward */
            firstReward: number | null;
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "win" | "lose" | "unfinished";
            /** Seed */
            seed: number;
        };
        /** ExperienceGoal */
        ExperienceGoal: {
            /**
             * First Seed
             * @default 1
             */
            first_seed?: number;
            /**
             * Loss Event
             * @default lose
             * @enum {string}
             */
            loss_event?: "lose" | "death";
            persona?: components["schemas"]["ExperiencePersona"] | null;
            /** Points */
            points: components["schemas"]["ExperiencePoint"][];
            /** Reward State */
            reward_state: string;
            /** Seeds */
            seeds: number;
            /** Strategy */
            strategy: string;
        };
        /** ExperienceGrid */
        ExperienceGrid: {
            /** Expected */
            expected: number;
            /** File */
            file: string;
            /** Maximum */
            maximum: number;
            /** Minimum */
            minimum: number;
            /** Step */
            step: number;
            /** Target */
            target: string;
        };
        /** ExperiencePersona */
        ExperiencePersona: {
            /**
             * Explore Rate
             * @default 0
             */
            explore_rate?: number;
            /**
             * First Screen Only
             * @default false
             */
            first_screen_only?: boolean;
            /**
             * Mistake Rate
             * @default 0
             */
            mistake_rate?: number;
            /** Preset */
            preset?: ("novice" | "casual" | "skilled" | "explorer") | null;
            /**
             * Reaction Delay Ms
             * @default 0
             */
            reaction_delay_ms?: number;
        };
        /** ExperiencePoint */
        ExperiencePoint: {
            /** Loss Max */
            loss_max: number;
            /** Loss Min */
            loss_min: number;
            /** Reward Max */
            reward_max: number;
            /** Reward Min */
            reward_min: number;
            /** Seconds */
            seconds: number;
        };
        /** ExperienceProgress */
        ExperienceProgress: {
            /** Checks */
            checks: components["schemas"]["GoalCheck"][];
            goal: components["schemas"]["ProjectExperienceGoal"] | null;
            /** History */
            history: components["schemas"]["GoalArchive"][];
            human: components["schemas"]["GoalObservation"] | null;
            /** Options */
            options: components["schemas"]["GoalLock"][];
            /** Revision */
            revision: string;
            /** Snapshot */
            snapshot: string;
            /**
             * Status
             * @enum {string}
             */
            status: "empty" | "pending" | "review" | "adjust" | "stopped" | "confirmed";
        };
        /** ExperienceProperty */
        ExperienceProperty: {
            /** Path */
            path: string;
            /** Target */
            target: string;
            /** Value */
            value: number;
        };
        /** ExperienceReport */
        ExperienceReport: {
            baseline: components["schemas"]["ExperienceSample"];
            best: components["schemas"]["ExperienceSample"];
            /** Best Value */
            best_value: number | null;
            /** Candidate Revision */
            candidate_revision: string;
            goal: components["schemas"]["ExperienceGoal"];
            holdout: components["schemas"]["ExperienceSample"] | null;
            /** Id */
            id: string;
            parameter: components["schemas"]["ExperienceGrid"] | null;
            /** Source Revision */
            source_revision: string;
            /** Trials */
            trials: components["schemas"]["ExperienceTrial"][];
        };
        /** ExperienceRunIn */
        ExperienceRunIn: {
            /** Expected Source Revision */
            expected_source_revision: string;
            goal: components["schemas"]["ExperienceGoal"];
            parameter?: components["schemas"]["ExperienceGrid"] | null;
        };
        /** ExperienceSample */
        ExperienceSample: {
            /**
             * Detail
             * @default
             */
            detail?: string;
            /** Distance */
            distance?: number | null;
            /** Episodes */
            episodes?: components["schemas"]["ExperienceEpisode"][];
            /** First Seed */
            first_seed: number;
            /** Points */
            points?: components["schemas"]["MeasuredPoint"][];
            /**
             * Status
             * @enum {string}
             */
            status: "passed" | "missed" | "unverified";
        };
        /** ExperienceState */
        ExperienceState: {
            /**
             * Detail
             * @default
             */
            detail?: string;
            goal: components["schemas"]["ExperienceGoal"] | null;
            /** Properties */
            properties: components["schemas"]["ExperienceProperty"][];
            report: components["schemas"]["ExperienceReport"] | null;
            /**
             * Runtime
             * @default dsl
             * @enum {string}
             */
            runtime?: "dsl" | "rules";
            /** Source Revision */
            source_revision: string;
            /** Strategies */
            strategies?: string[];
        };
        /** ExperienceTrial */
        ExperienceTrial: {
            /** Detail */
            detail: string;
            /** Distance */
            distance: number | null;
            /**
             * Status
             * @enum {string}
             */
            status: "passed" | "missed" | "unverified";
            /** Value */
            value: number;
        };
        /** ExperimentFeedback */
        ExperimentFeedback: {
            /** Id */
            id: string;
            /** Observation */
            observation: string;
        };
        /** ExpertMapping */
        ExpertMapping: {
            /** Engine */
            engine: string;
            /** Roles */
            roles: string[];
        };
        /** ExplorationState */
        ExplorationState: {
            latest: components["schemas"]["ExploreResult"] | null;
            /** Snapshot */
            snapshot: string;
            /** Team Available */
            team_available: boolean;
            /** Warning */
            warning?: string | null;
        };
        /** ExploreCheck */
        ExploreCheck: {
            /** Name */
            name: string;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
        };
        /** ExploreChoice */
        ExploreChoice: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: string;
            /** Expected Snapshot */
            expected_snapshot: string;
        };
        /** ExploreRequest */
        ExploreRequest: {
            /** Expected Revision */
            expected_revision: string;
            /** Expected Snapshot */
            expected_snapshot: string;
            /**
             * Goal
             * @default win
             * @enum {string}
             */
            goal?: "win" | "score";
            /** Parameter Id */
            parameter_id: string;
            /** Route Id */
            route_id?: string | null;
            /**
             * Source
             * @default check
             * @enum {string}
             */
            source?: "check" | "local" | "swarmflow";
            /**
             * Token Budget
             * @default 4096
             */
            token_budget?: number;
        };
        /** ExploreResult */
        ExploreResult: {
            /** Checks */
            checks: components["schemas"]["ExploreCheck"][];
            /** Detail */
            detail: string;
            /** Device */
            device: string;
            /** Excluded */
            excluded: string[];
            /** Guard Count */
            guard_count: number;
            /** Id */
            id: string;
            /** Metric */
            metric: string | null;
            parameter: components["schemas"]["TuningParameter"];
            /** Previous Failures */
            previous_failures: number[];
            request: components["schemas"]["ExploreRequest"];
            /** Route Name */
            route_name: string;
            /** Seed */
            seed: number;
            /** Selected */
            selected: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "kept" | "checked" | "undecided" | "compared" | "blocked" | "verified";
            /** Tokens */
            tokens: number | null;
            /** Trials */
            trials: components["schemas"]["ExploreTrial"][];
        };
        /** ExploreTrial */
        ExploreTrial: {
            /** Evidence Id */
            evidence_id: string;
            /** Frame Url */
            frame_url: string | null;
            /** Phase */
            phase: string | null;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
            /** Score */
            score: number | null;
            /** Sources */
            sources: string[];
            /** Tuning Sha */
            tuning_sha: string;
            /** Value */
            value: number;
        };
        /** ExportMotions */
        ExportMotions: {
            /** Clip Names */
            clip_names: string[];
            /**
             * Look At Node
             * @default
             */
            look_at_node?: string;
            /** Source Asset Id */
            source_asset_id: string;
            /** Working Asset Id */
            working_asset_id?: string | null;
            /**
             * Working File
             * @default
             */
            working_file?: string;
        };
        /** ExternalIn */
        ExternalIn: {
            /** Edit Id */
            edit_id?: string | null;
            /** Expected Revision */
            expected_revision: number;
            /**
             * Method
             * @default
             */
            method?: string;
            /** Request Id */
            request_id: string;
            result: components["schemas"]["StageResult"];
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Target Slots */
            target_slots?: string[];
            /** Version Id */
            version_id: string;
        };
        /** ExtractIn */
        ExtractIn: {
            /** Model Policy */
            model_policy?: ("fast" | "balanced" | "quality") | null;
            /**
             * Numeric Only
             * @default false
             */
            numeric_only?: boolean;
        };
        /** FailureCandidateInput */
        FailureCandidateInput: {
            /** Expected Digest */
            expected_digest: string;
        };
        /** FeedbackIn */
        FeedbackIn: {
            /**
             * Confirmed
             * @constant
             */
            confirmed: true;
            /**
             * Decision
             * @enum {string}
             */
            decision: "keep" | "adjust" | "stop";
            /** Expected Revision */
            expected_revision: string;
            /** Experience Goal Token */
            experience_goal_token?: string | null;
            /**
             * Highlights
             * @default
             */
            highlights?: string;
            /**
             * Next Change
             * @default
             */
            next_change?: string;
            /** Observations */
            observations: string;
            /**
             * Player
             * @default self
             * @enum {string}
             */
            player?: "self" | "other";
            /** Reason */
            reason: string;
            /**
             * Replay
             * @default unknown
             * @enum {string}
             */
            replay?: "yes" | "no" | "unknown";
            /** Request Id */
            request_id: string;
            /** Reviewer */
            reviewer: string;
            /**
             * Understanding
             * @default unknown
             * @enum {string}
             */
            understanding?: "yes" | "with_help" | "no" | "unknown";
        };
        /** FileIn */
        FileIn: {
            /** Content */
            content: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** FileSnapshot */
        FileSnapshot: {
            /** Content */
            content: string;
            /** Path */
            path: string;
            /** Revision */
            revision: string;
            /** Truncated */
            truncated: boolean;
        };
        /** FilmChapter */
        FilmChapter: {
            /** Caption */
            caption: string;
            /**
             * Comparison
             * @default false
             */
            comparison?: boolean;
            /** Images */
            images?: string[];
            /**
             * Kind
             * @enum {string}
             */
            kind: "idea" | "prototype" | "issue" | "play" | "failure" | "feedback" | "evolution" | "experiment" | "showcase";
            /** Seconds */
            seconds: number;
            /** Source */
            source: string;
            /** Title */
            title: string;
        };
        /** FilmFinding */
        FilmFinding: {
            /** Detail */
            detail: string;
            /** Next Step */
            next_step: string;
            /** Title */
            title: string;
        };
        /** FilmRequest */
        FilmRequest: {
            /**
             * Capture Game
             * @default true
             */
            capture_game?: boolean;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Include Experiments
             * @default true
             */
            include_experiments?: boolean;
            /**
             * Include Feedback
             * @default false
             */
            include_feedback?: boolean;
            /**
             * Include Prompt
             * @default false
             */
            include_prompt?: boolean;
        };
        /** FitIn */
        FitIn: {
            /** Asset Id */
            asset_id: string;
            slot: components["schemas"]["FitSlot"];
        };
        /** FitSlot */
        FitSlot: {
            /**
             * Anchor
             * @default floor
             * @enum {string}
             */
            anchor?: "floor" | "wall" | "ceiling" | "free";
            /** Bbox */
            bbox: [
                [
                    number,
                    number,
                    number
                ],
                [
                    number,
                    number,
                    number
                ]
            ];
            /** Check Id */
            check_id?: string | null;
            /** Id */
            id: string;
            /**
             * Rotationy
             * @default 0
             */
            rotationY?: number;
        };
        /** ForecastRequest */
        ForecastRequest: {
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
            /** Values */
            values: {
                [key: string]: number | [
                    number,
                    number
                ];
            };
        };
        /** ForecastRow */
        ForecastRow: {
            /** After */
            after: boolean | null;
            /** After Range */
            after_range: [
                number,
                number
            ] | null;
            /** Before */
            before: boolean | null;
            /** Before Range */
            before_range: [
                number,
                number
            ] | null;
            /** Column */
            column: number;
            /** Comparison */
            comparison: boolean;
            /** Fields */
            fields: string[];
            /** Hops */
            hops: components["schemas"]["ForecastSite"][];
            /** Line */
            line: number;
            /** Parameters */
            parameters: string[];
            /** Path */
            path: string;
            /** Rules */
            rules: string[];
            /**
             * Status
             * @enum {string}
             */
            status: "changed" | "possible" | "unchanged" | "unknown";
            /** Text */
            text: string;
        };
        /** ForecastSite */
        ForecastSite: {
            /** Column */
            column: number;
            /** Line */
            line: number;
            /** Path */
            path: string;
            /** Text */
            text: string;
        };
        /** ForkIn */
        ForkIn: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * Feedback
             * @default
             */
            feedback?: string;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Target Slots */
            target_slots?: string[];
            /** Version Id */
            version_id: string;
        };
        /** FrameBudget */
        FrameBudget: {
            /** Count */
            count: number;
            /** Fps Target */
            fps_target: number | null;
            /** Max Task Ms */
            max_task_ms: number | null;
            /** P95 Ms */
            p95_ms: number | null;
            /**
             * Sampling
             * @enum {string}
             */
            sampling: "route" | "peak" | "peak_replay";
            /** Source Step */
            source_step: number | null;
            /**
             * Status
             * @enum {string}
             */
            status: "within" | "over" | "unmeasured";
        };
        /** FusionCheck */
        FusionCheck: {
            /**
             * Device
             * @enum {string}
             */
            device: "desktop" | "mobile";
            /** Name */
            name: string;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
        };
        /** FusionChoice */
        FusionChoice: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** FusionRequest */
        FusionRequest: {
            demo?: components["schemas"]["TuningDemo"] | null;
            /** Expected Revision */
            expected_revision: string;
            left: components["schemas"]["ParameterEdit"];
            right: components["schemas"]["ParameterEdit"];
            /** Route Id */
            route_id?: string | null;
        };
        /** FusionResult */
        FusionResult: {
            /** Actions */
            actions: string[];
            /** Device */
            device: string;
            /** Guard Count */
            guard_count: number;
            request: components["schemas"]["FusionRequest"];
            review: components["schemas"]["FusionReview"] | null;
            /** Seed */
            seed: number;
            /** Source Name */
            source_name: string;
            /** Trials */
            trials: components["schemas"]["FusionTrial"][];
        };
        /** FusionReview */
        FusionReview: {
            /** Checks */
            checks: components["schemas"]["FusionCheck"][];
            /** Passed */
            passed: boolean;
            /** Replay Id */
            replay_id: string;
            /**
             * Slot
             * @enum {string}
             */
            slot: "B" | "C" | "D";
        };
        /** FusionTrial */
        FusionTrial: {
            /** Comparable */
            comparable: boolean;
            /** First Difference */
            first_difference: number | null;
            /** Frames */
            frames: {
                [key: string]: string;
            };
            /** Id */
            id: string;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
            /**
             * Slot
             * @enum {string}
             */
            slot: "A" | "B" | "C" | "D";
            /** States */
            states: {
                [key: string]: string | number | boolean;
            }[];
        };
        /** GalleryGame */
        GalleryGame: {
            cover?: components["schemas"]["CoverChoice"] | null;
            /**
             * Description
             * @default
             */
            description?: string;
            /** Expected Revision */
            expected_revision: string;
            /** Project Id */
            project_id: string;
            /**
             * Scope
             * @enum {string}
             */
            scope: "trial" | "full";
        };
        /** GalleryIn */
        GalleryIn: {
            /**
             * Description
             * @default
             */
            description?: string;
            /** Games */
            games: components["schemas"]["GalleryGame"][];
            /**
             * Public Content Confirmed
             * @constant
             */
            public_content_confirmed: true;
            /** Title */
            title: string;
        };
        /** GameAudioInput */
        GameAudioInput: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "music" | "sfx";
            /**
             * Name
             * @default
             */
            name?: string;
            /** Prompt */
            prompt: string;
            /**
             * Seconds
             * @default 4
             */
            seconds?: number;
        };
        /** GameComponent */
        GameComponent: {
            /** Agent Instructions */
            agent_instructions: string;
            /**
             * Canvas Summary
             * @default
             */
            canvas_summary?: string;
            /**
             * Category
             * @enum {string}
             */
            category: "ui" | "gameplay" | "combat" | "progression" | "effects" | "system";
            /** Dependencies */
            dependencies?: string[];
            /** Description */
            description: string;
            /** Engines */
            engines: string[];
            /** Features */
            features?: string[];
            /** Files */
            files: components["schemas"]["ComponentFile"][];
            /** Id */
            id: string;
            /** Interfaces */
            interfaces?: string[];
            /**
             * License
             * @default UNLICENSED
             */
            license?: string;
            /** Name */
            name: string;
            preview?: components["schemas"]["ComponentPreview"] | null;
            /** Tags */
            tags?: string[];
            /** Version */
            version: string;
        };
        /** GameContract */
        GameContract: {
            /** Contract Hash */
            contract_hash: string;
            /** Engine */
            engine: string;
            /** Items */
            items: components["schemas"]["ContractItem"][];
            /** Source Revision */
            source_revision: string;
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
        };
        /** GameHealthReport */
        GameHealthReport: {
            /** Checked Revision */
            checked_revision: string | null;
            /** Checks */
            checks: components["schemas"]["HealthCheck"][];
            /** Current Revision */
            current_revision: string;
            /** Goal */
            goal: string | null;
            /** Reason */
            reason: string;
            /** Run Id */
            run_id: string | null;
            /**
             * State
             * @enum {string}
             */
            state: "unverified" | "checking" | "passed" | "failed" | "incomplete" | "stale";
        };
        /** GameMind */
        GameMind: {
            /** Browser Note */
            browser_note: string;
            /** Browser Ready */
            browser_ready: boolean;
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Plans */
            plans: components["schemas"]["MindPlan"][];
            /** Question */
            question: string;
            /** Revision */
            revision: string;
            /** Sections */
            sections: components["schemas"]["MindSection"][];
            /** Stage */
            stage: string;
            /** Warnings */
            warnings: string[];
        };
        /** GameTuning */
        GameTuning: {
            /** Parameters */
            parameters: components["schemas"]["TuningParameter"][];
            /**
             * Version
             * @constant
             */
            version: 1;
        };
        /** Gene */
        Gene: {
            /** Description */
            description: string;
            /**
             * Excludes
             * @default []
             */
            excludes?: string[];
            /** Families */
            families: ("ice" | "trail" | "lights" | "pulse")[];
            /** Id */
            id: string;
            /** Interface */
            interface: string;
            /** Name */
            name: string;
            /**
             * Parameter
             * @default
             */
            parameter?: string;
            /**
             * Requires
             * @default []
             */
            requires?: string[];
            /** Scenario */
            scenario: string;
            /** State */
            state: string;
        };
        /** GenerateIn */
        GenerateIn: {
            /** Acknowledge Job Id */
            acknowledge_job_id?: string | null;
            /** Expected Revision */
            expected_revision?: string | null;
            /** Node Id */
            node_id: string;
            /** Request Id */
            request_id: string;
        };
        /** GenerationOptions */
        GenerationOptions: {
            /**
             * Image
             * @default true
             */
            image?: boolean;
            /**
             * Model3D
             * @default true
             */
            model3d?: boolean;
            /** Music */
            music?: boolean | null;
            /** Sfx */
            sfx?: boolean | null;
            /** Tts */
            tts?: boolean | null;
            /** Video */
            video?: boolean | null;
        };
        /** GoalArchive */
        GoalArchive: {
            /** Ended At */
            ended_at: string;
            /** Id */
            id: string;
            /** Question */
            question: string;
        };
        /** GoalCheck */
        GoalCheck: {
            /** Detail */
            detail: string;
            /** Evidence Id */
            evidence_id?: string | null;
            /** First Failure */
            first_failure?: number | null;
            /** Id */
            id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "stale" | "changed" | "passed" | "failed" | "unverified";
        };
        /** GoalLock */
        GoalLock: {
            /**
             * Device
             * @enum {string}
             */
            device: "desktop" | "mobile";
            /** Fingerprint */
            fingerprint: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Revision */
            revision: number;
        };
        /** GoalObservation */
        GoalObservation: {
            /** Created At */
            created_at: string;
            /**
             * Decision
             * @enum {string}
             */
            decision: "keep" | "adjust" | "stop";
            /** Id */
            id: string;
            /** Reason */
            reason: string;
        };
        /** GoalSnapshot */
        GoalSnapshot: {
            /** Expected Revision */
            expected_revision: string;
            /** Expected Snapshot */
            expected_snapshot: string;
        };
        /** GodotAlternative */
        GodotAlternative: {
            /** Build Sha */
            build_sha: string;
            /** Comparable Steps */
            comparable_steps: number;
            /** Engine Version */
            engine_version: string;
            /** First Difference */
            first_difference: number | null;
            /**
             * Fps
             * @default 60
             * @constant
             */
            fps?: 60;
            /** Name */
            name: string;
            /** Report Sha */
            report_sha: string;
            /** Revision */
            revision: string;
            /** Runner Sha */
            runner_sha: string;
            /** Scenario Sha */
            scenario_sha: string;
            /** Scene */
            scene: string;
            /** Steps */
            steps: components["schemas"]["GodotStep"][];
        };
        /** GodotObservation */
        GodotObservation: {
            /** Alternatives */
            alternatives?: components["schemas"]["GodotAlternative"][];
            /** Build Sha */
            build_sha: string;
            /** Engine Version */
            engine_version: string;
            /**
             * Fps
             * @default 60
             * @constant
             */
            fps?: 60;
            /** Report Sha */
            report_sha: string;
            /** Revision */
            revision: string;
            /** Runner Sha */
            runner_sha: string;
            /** Scenario Sha */
            scenario_sha: string;
            /** Scene */
            scene: string;
            /**
             * Scope
             * @default native_logic
             * @constant
             */
            scope?: "native_logic";
            /** Steps */
            steps: components["schemas"]["GodotStep"][];
        };
        /** GodotObservationRequest */
        GodotObservationRequest: {
            /** Expected Revision */
            expected_revision: string;
        };
        /** GodotStep */
        GodotStep: {
            /** Action */
            action: string;
            /** After */
            after: boolean | number | string;
            /** Before */
            before: boolean | number | string;
            /** End Frame */
            end_frame: number;
            /** Node */
            node: string;
            /** Property */
            property: string;
            /** Start Frame */
            start_frame: number;
            /** Step */
            step: number;
        };
        /** Habits */
        Habits: {
            /** Action Holds */
            action_holds?: {
                [key: string]: number[];
            };
            /**
             * Actions
             * @default {}
             */
            actions?: {
                [key: string]: number;
            };
            /**
             * Gaps
             * @default [
             *       0,
             *       0,
             *       0,
             *       0,
             *       0
             *     ]
             */
            gaps?: number[];
            /**
             * Holds
             * @default [
             *       0,
             *       0,
             *       0,
             *       0,
             *       0
             *     ]
             */
            holds?: number[];
            /**
             * Repeats
             * @default 0
             */
            repeats?: number;
            /**
             * Samples
             * @default 0
             */
            samples?: number;
        };
        /** HealthCheck */
        HealthCheck: {
            /** Detail */
            detail: string;
            /** Id */
            id: string;
            /** Next Step */
            next_step: string;
            /** Source */
            source: string;
            /**
             * Status
             * @enum {string}
             */
            status: "passed" | "failed" | "unverified" | "stale" | "not_applicable";
            /** Title */
            title: string;
        };
        /** HealthStatus */
        HealthStatus: {
            /** Ok */
            ok: boolean;
            /** Version */
            version: string;
        };
        /** HeatmapCell */
        HeatmapCell: {
            /** Count */
            count: number;
            /** Grid X */
            grid_x: number;
            /** Grid Y */
            grid_y: number;
        };
        /** Hints */
        Hints: {
            /** Clarity */
            clarity: string;
            /** Execution */
            execution: string;
            /** Strategy */
            strategy: string;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /** ImageIn */
        ImageIn: {
            /** Prompt */
            prompt: string;
            /** Provider */
            provider?: string | null;
            /**
             * Purpose
             * @default concept
             * @enum {string}
             */
            purpose?: "concept" | "sprite" | "texture" | "ui" | "background" | "icon";
            /** Reference Asset Id */
            reference_asset_id?: string | null;
            /**
             * Size
             * @default 1024x1024
             */
            size?: string;
            /**
             * Style
             * @default
             */
            style?: string;
        };
        /** ImpactCheck */
        ImpactCheck: {
            /** Baseline Id */
            baseline_id: string;
            /** Device */
            device: string;
            /** Duration Ms */
            duration_ms: number | null;
            /** Field */
            field: string;
            /** Input Label */
            input_label: string;
            /** Label */
            label: string;
            /** Name */
            name: string;
            /** Operator */
            operator: string;
            /** Revision */
            revision: number;
            /** Seed */
            seed: number | null;
            /** Step */
            step: number;
            /** Threshold Changed */
            threshold_changed: boolean;
            /** Value */
            value: boolean | number | string | null;
        };
        /** ImpactDecision */
        ImpactDecision: {
            /** Id */
            id: string;
            /** Revision */
            revision: number;
            /** Text */
            text: string;
        };
        /** ImpactDesign */
        ImpactDesign: {
            /** Name */
            name: string;
            /** Reason */
            reason: string;
            /** Source */
            source: string;
            /** Target */
            target: string;
        };
        /** Install */
        Install: {
            /** Asset Id */
            asset_id: string;
            /** Expected Version */
            expected_version?: number | null;
            expert?: components["schemas"]["ExpertMapping"] | null;
            /**
             * Kind
             * @default skill
             * @enum {string}
             */
            kind?: "skill" | "expert" | "plugin";
            /** Market Url */
            market_url: string;
            /** Sha256 */
            sha256: string;
            /** Version */
            version: string;
        };
        /** InstallGameComponent */
        InstallGameComponent: {
            component: components["schemas"]["GameComponent"];
            /** Effect Asset Ids */
            effect_asset_ids?: string[];
        };
        JsonValue: unknown;
        /** KeepMechanic */
        KeepMechanic: {
            /** Fingerprint */
            fingerprint: string;
            recipe: components["schemas"]["MechanicRequest"];
            /** Request Id */
            request_id: string;
        };
        /** KeepMotionExample */
        KeepMotionExample: {
            /** Expected Revision */
            expected_revision: string;
            /** Fingerprint */
            fingerprint: string;
            /** Request Id */
            request_id: string;
            /** Values */
            values?: {
                [key: string]: number;
            };
        };
        /** KnowledgeInput */
        KnowledgeInput: {
            /** Content */
            content: string;
            /** Engines */
            engines?: string[];
            /** Expected Version */
            expected_version?: number | null;
            /** Project Id */
            project_id?: string | null;
            /** Roles */
            roles?: string[];
            /**
             * Source
             * @default
             */
            source?: string;
            /**
             * Status
             * @default draft
             * @enum {string}
             */
            status?: "draft" | "published" | "archived";
            /** Tags */
            tags?: string[];
            /** Title */
            title: string;
        };
        /** KnowledgeRestore */
        KnowledgeRestore: {
            /** Expected Version */
            expected_version: number;
            /** Version */
            version: number;
        };
        /** LabDecision */
        LabDecision: {
            /** Applied */
            applied: boolean;
            /** Candidate Key */
            candidate_key: string;
            /** Candidates */
            candidates: number;
            /** Config Sha */
            config_sha?: string | null;
            /** Conflicts */
            conflicts: number;
            /** Hz */
            hz?: number | null;
            /** Logic Seed */
            logic_seed?: number | null;
            /** Mapping */
            mapping?: string | null;
            /** Page */
            page: number;
            /** Proposed */
            proposed: number;
            /** Reason */
            reason: string;
            /** Rules Sha */
            rules_sha?: string | null;
            /** Samples */
            samples: number;
            /**
             * Strategy
             * @enum {string}
             */
            strategy: "observed" | "one_step" | "quickjs" | "dsl" | "previous_inputs" | "fallback";
        };
        /** LabHint */
        LabHint: {
            /** Check Path */
            check_path?: string | null;
            /** Device */
            device: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "failed_check" | "previous_inputs";
            /** Reason */
            reason: string;
            /** Seed */
            seed: number;
            /**
             * Source
             * @enum {string}
             */
            source: "ordinary" | "regression";
            /** Source Revision */
            source_revision: string;
            /** Steps */
            steps: number;
        };
        /** LabHints */
        LabHints: {
            /** Can Trace */
            can_trace: boolean;
            /** Items */
            items: components["schemas"]["LabHint"][];
            /** Revision */
            revision: string;
        };
        /** LabPin */
        LabPin: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** LabRecording */
        LabRecording: {
            /** Dependencies Complete */
            dependencies_complete: boolean;
            /** Report Url */
            report_url: string;
            /** Seed */
            seed: number;
        };
        /** LabRequest */
        LabRequest: {
            /**
             * Budget
             * @default 5
             */
            budget?: number;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Goal
             * @default auto
             * @enum {string}
             */
            goal?: "auto" | "win" | "score" | "explore";
            /** Hint Id */
            hint_id?: string | null;
            /**
             * Ordering
             * @default off
             * @enum {string}
             */
            ordering?: "off" | "shadow" | "rank";
            /**
             * Prefer Previous
             * @default false
             */
            prefer_previous?: boolean;
            /** Route Id */
            route_id?: string | null;
        };
        /** LabResult */
        LabResult: {
            /** Best Index */
            best_index: number | null;
            /** Budget */
            budget: number;
            /** Decisions */
            decisions?: components["schemas"]["LabDecision"][];
            /** Detail */
            detail: string;
            /** Device */
            device: string;
            /**
             * Goal
             * @enum {string}
             */
            goal: "win" | "score" | "explore";
            /** Metric */
            metric: string | null;
            /**
             * Ordering
             * @default off
             * @enum {string}
             */
            ordering?: "off" | "shadow" | "rank";
            /** Revision */
            revision: string;
            /** Seed */
            seed: number;
            /** Source Name */
            source_name: string;
            /**
             * Status
             * @enum {string}
             */
            status: "confirmed" | "unstable" | "not_found" | "already_won";
            /** Suggestion */
            suggestion: string;
            /** Trials */
            trials: components["schemas"]["LabTrial"][];
        };
        /** LabTraceRequest */
        LabTraceRequest: {
            /** Expected Revision */
            expected_revision: string;
            /** Route Id */
            route_id: string;
        };
        /** LabTrial */
        LabTrial: {
            /** Actions */
            actions: string[];
            /** Change */
            change: string;
            /** Discovery */
            discovery?: string | null;
            /** Frame Url */
            frame_url: string | null;
            /** Id */
            id: string;
            /** New States */
            new_states: number;
            /** Phase */
            phase: string | null;
            /** Problem */
            problem: string | null;
            /** Report Url */
            report_url: string;
            /** Score */
            score: number | null;
            /** Signals */
            signals: string[];
        };
        /** Lesson */
        Lesson: {
            /**
             * Beat Ms
             * @default 0
             */
            beat_ms?: number;
            /** Decisions */
            decisions: number;
            /**
             * Demo Url
             * @default
             */
            demo_url?: string;
            /**
             * Family
             * @enum {string}
             */
            family: "ice" | "trail" | "lights" | "pulse";
            /** Genes */
            genes: string[];
            /** Mandatory Wait */
            mandatory_wait: boolean;
            /** Miss */
            miss: string;
            /** Objective */
            objective: string;
            /** Prior */
            prior: number;
            /** Rejected */
            rejected: {
                [key: string]: number;
            };
            /** Routes */
            routes: components["schemas"]["Solution"][];
            /** States */
            states: number;
            /** Tried */
            tried: number;
            /** Witnesses */
            witnesses: {
                [key: string]: string;
            };
        };
        /** LivePermissionDecision */
        LivePermissionDecision: {
            /** Option */
            option: string;
        };
        /** LocalModelIn */
        LocalModelIn: {
            /** Path */
            path: string;
            /** Request Id */
            request_id: string;
        };
        /** MCPInput */
        MCPInput: {
            /** Args */
            args?: string[];
            /**
             * Command
             * @default
             */
            command?: string;
            /** Description */
            description: string;
            /**
             * Enabled
             * @default false
             */
            enabled?: boolean;
            /** Env */
            env?: {
                [key: string]: string;
            };
            /** Expected Version */
            expected_version?: number | null;
            /** Headers */
            headers?: {
                [key: string]: string;
            };
            /** Name */
            name: string;
            /** Roles */
            roles?: string[];
            /**
             * Transport
             * @default http
             * @enum {string}
             */
            transport?: "http" | "stdio";
            /**
             * Trusted
             * @default false
             */
            trusted?: boolean;
            /**
             * Url
             * @default
             */
            url?: string;
        };
        /** MeasuredPoint */
        MeasuredPoint: {
            /** Loss */
            loss: number;
            /** Reward */
            reward: number;
            /** Seconds */
            seconds: number;
        };
        /** MechanicIdea */
        MechanicIdea: {
            /** Fingerprint */
            fingerprint: string;
            /** Gameplay Revision */
            gameplay_revision: string;
            /** Lessons */
            lessons: components["schemas"]["Lesson"][];
            /** Title */
            title: string;
            /**
             * Url
             * @default
             */
            url?: string;
        };
        /** MechanicRequest */
        MechanicRequest: {
            /**
             * Delay
             * @default 2
             */
            delay?: number;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Family
             * @default ice
             * @enum {string}
             */
            family?: "ice" | "trail" | "lights" | "pulse";
            /** Genes */
            genes?: string[];
            /**
             * Intent
             * @default
             */
            intent?: string;
            /**
             * Limit
             * @default 10
             */
            limit?: number;
            /**
             * Mode
             * @enum {string}
             */
            mode: "invent" | "compose" | "teach";
            /**
             * Period
             * @default 2
             */
            period?: number;
            /**
             * Seconds
             * @default 30
             */
            seconds?: number;
            /**
             * Seed
             * @default 123
             */
            seed?: number;
        };
        /** MechanicResult */
        MechanicResult: {
            /** Ideas */
            ideas: components["schemas"]["MechanicIdea"][];
            /** Warnings */
            warnings: string[];
        };
        /** MediaRoute */
        MediaRoute: {
            /** Baseline Id */
            baseline_id: string | null;
            /** Baseline Revision */
            baseline_revision: number | null;
            comparison: components["schemas"]["PerformanceComparison"] | null;
            /** Contract Hash */
            contract_hash: string | null;
            /** Device */
            device: string;
            /** Goal Check */
            goal_check: boolean;
            /** Id */
            id: string;
            /** Name */
            name: string;
            performance: components["schemas"]["FrameBudget"];
            /** Recording */
            recording: components["schemas"]["EvidenceFrame"][];
            /** Report Url */
            report_url: string;
            /** Revision */
            revision: string;
            /** Run Id */
            run_id: string | null;
            /** Seed */
            seed: number | null;
            /**
             * Source
             * @enum {string}
             */
            source: "regression" | "delivery" | "recorded" | "goal";
            /** Split Capture */
            split_capture: boolean;
            /** Steps */
            steps: components["schemas"]["MediaStep"][];
            /** Viewport */
            viewport: string;
            /** Warnings */
            warnings: string[];
        };
        /** MediaStep */
        MediaStep: {
            /** Action */
            action: string;
            /** Audio Peak */
            audio_peak: {
                [key: string]: number;
            };
            /** Changes */
            changes: string[];
            /** Duration Ms */
            duration_ms: number;
            /** Events */
            events: components["schemas"]["MotionEvent"][];
            /** Frame Assets */
            frame_assets: string[];
            /** Frames */
            frames: components["schemas"]["EvidenceFrame"][];
            /** Label */
            label: string;
            /** Rendered Models */
            rendered_models: string[];
            /** Step */
            step: number;
        };
        /** MemoryCreate */
        MemoryCreate: {
            /**
             * Kind
             * @default decision
             * @enum {string}
             */
            kind?: "decision" | "correction" | "failure" | "rejected";
            /** Text */
            text: string;
        };
        /** MemoryIn */
        MemoryIn: {
            /** Confirm */
            confirm?: true | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision?: number | null;
            /** Restore Revision */
            restore_revision?: number | null;
            rule_change?: components["schemas"]["RuleChangeIn"] | null;
            /** Rule Key */
            rule_key?: string | null;
            /** State */
            state?: ("active" | "resolved" | "superseded") | null;
            /** Text */
            text?: string | null;
        };
        /** MindAsset */
        MindAsset: {
            /** Asset Id */
            asset_id?: string | null;
            /**
             * Budgets
             * @default []
             */
            budgets?: components["schemas"]["AssetBudget"][];
            /**
             * Clips
             * @default []
             */
            clips?: components["schemas"]["MotionClip"][];
            /**
             * Dependencies
             * @default []
             */
            dependencies?: string[];
            /** Imported Sha256 */
            imported_sha256?: string | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "model" | "image" | "audio" | "video";
            /** Measurement Url */
            measurement_url?: string | null;
            /**
             * Origin
             * @default untracked
             */
            origin?: string;
            /** Path */
            path: string;
            /**
             * References
             * @default []
             */
            references?: components["schemas"]["AssetReference"][];
            /**
             * Required Clips
             * @default []
             */
            required_clips?: string[];
            /** Sha256 */
            sha256?: string | null;
            /** Size */
            size?: number | null;
            /**
             * Slots
             * @default []
             */
            slots?: string[];
            /** Source Sha256 */
            source_sha256?: string | null;
            /**
             * Warnings
             * @default []
             */
            warnings?: string[];
        };
        /** MindAssetGraph */
        MindAssetGraph: {
            /** Animations */
            animations: components["schemas"]["MotionBinding"][];
            /** Assets */
            assets: components["schemas"]["MindAsset"][];
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Goal */
            goal: string | null;
            human: components["schemas"]["GoalObservation"] | null;
            /** Revision */
            revision: string;
            /** Routes */
            routes: components["schemas"]["MediaRoute"][];
            /** Warnings */
            warnings: string[];
        };
        /** MindItem */
        MindItem: {
            /** Id */
            id: string;
            /** Label */
            label: string;
        };
        /** MindPlan */
        MindPlan: {
            /** Basis */
            basis: string;
            /** Check */
            check: string;
            /** Feedback Id */
            feedback_id?: string | null;
            /**
             * Id
             * @enum {string}
             */
            id: "direction" | "prototype" | "systems" | "art" | "release" | "iteration" | "rethink";
            /** Steps */
            steps: components["schemas"]["MindStep"][];
            /** Title */
            title: string;
        };
        /** MindSection */
        MindSection: {
            /** Count */
            count: number;
            /** Items */
            items: components["schemas"]["MindItem"][];
            /**
             * Kind
             * @enum {string}
             */
            kind: "design" | "files" | "assets" | "memory" | "history" | "notes" | "knowledge" | "drafts";
        };
        /** MindStep */
        MindStep: {
            /** Role */
            role: string;
            /** Task */
            task: string;
        };
        /** ModelIn */
        ModelIn: {
            /** Image Asset Id */
            image_asset_id?: string | null;
            /**
             * Mode
             * @enum {string}
             */
            mode: "parametric" | "text" | "image";
            /**
             * Prompt
             * @default
             */
            prompt?: string;
            /** Provider */
            provider?: string | null;
            spec?: components["schemas"]["ModelSpec"] | null;
        };
        /** ModelMaterial */
        ModelMaterial: {
            /**
             * Alpha
             * @default 1
             */
            alpha?: number;
            /**
             * Color
             * @description sRGB 0-1（十六进制 / 255）
             */
            color: [
                number,
                number,
                number
            ];
            /**
             * Emission
             * @description 自发光强度，0 为不发光
             * @default 0
             */
            emission?: number;
            /** Id */
            id: string;
            /**
             * Metallic
             * @default 0
             */
            metallic?: number;
            /**
             * Roughness
             * @default 0.5
             */
            roughness?: number;
        };
        /** ModelOffer */
        ModelOffer: {
            /** Cached Points Per 1K */
            cached_points_per_1k: number;
            /** Input Points Per 1K */
            input_points_per_1k: number;
            /**
             * Label
             * @default
             */
            label?: string;
            /** Max Output Tokens */
            max_output_tokens: number;
            /** Model */
            model: string;
            /** Output Points Per 1K */
            output_points_per_1k: number;
            /** Run Limit Points */
            run_limit_points: number;
            /**
             * Vision
             * @default true
             */
            vision?: boolean;
        };
        /** ModelPart */
        ModelPart: {
            array?: components["schemas"]["PartArray"] | null;
            /**
             * Bevel
             * @default 0
             */
            bevel?: number;
            /** Cut By */
            cut_by?: string[];
            /**
             * Cutter
             * @description 切割体：不渲染，只用于在 cut_by 它的零件上挖孔
             * @default false
             */
            cutter?: boolean;
            /** Id */
            id: string;
            /** Material */
            material?: string | null;
            /**
             * Position
             * @description 中心位置，Z 轴向上，-Y 为正面
             */
            position: [
                number,
                number,
                number
            ];
            /**
             * Rotation
             * @description 欧拉角（弧度）
             * @default [
             *       0,
             *       0,
             *       0
             *     ]
             */
            rotation?: [
                number,
                number,
                number
            ];
            /**
             * Segments
             * @default 32
             */
            segments?: number;
            /**
             * Shape
             * @enum {string}
             */
            shape: "box" | "cylinder" | "sphere" | "torus" | "cone" | "capsule" | "hemisphere" | "tube";
            /**
             * Size
             * @description 包围盒尺寸 (x, y, z)，单位米
             */
            size: [
                number,
                number,
                number
            ];
            /**
             * Wall
             * @description 仅 tube：壁厚
             */
            wall?: number | null;
        };
        /** ModelSpec */
        ModelSpec: {
            /** Description */
            description: string;
            /** Materials */
            materials: components["schemas"]["ModelMaterial"][];
            /**
             * Origin
             * @description 导出时的原点：底面中心（角色/道具）或几何中心
             * @default ground_center
             * @enum {string}
             */
            origin?: "ground_center" | "center";
            /** Parts */
            parts: components["schemas"]["ModelPart"][];
            /** Title */
            title: string;
        };
        /** ModelTest */
        ModelTest: {
            /** Api Key */
            api_key: string;
            /** Base Url */
            base_url: string;
            /** Model */
            model: string;
            /**
             * Protocol
             * @default openai
             * @enum {string}
             */
            protocol?: "openai" | "openai_responses" | "anthropic" | "google";
            /**
             * Reasoning Effort
             * @default auto
             * @enum {string}
             */
            reasoning_effort?: "auto" | "off" | "low" | "medium" | "high" | "max" | "ultra" | "persistent";
            /** Role */
            role?: string | null;
        };
        /** MotionAdjustment */
        MotionAdjustment: {
            /**
             * Heading
             * @default 0
             */
            heading?: number;
            /**
             * Hipsoffset
             * @default 0
             */
            hipsOffset?: number;
            /**
             * Inplace
             * @default false
             */
            inPlace?: boolean;
            /**
             * Plantfeet
             * @default false
             */
            plantFeet?: boolean;
        };
        /** MotionBinding */
        MotionBinding: {
            /** Asset Id */
            asset_id: string | null;
            /** Canvas Id */
            canvas_id: string;
            /** Clip */
            clip: string;
            /** Clip Index */
            clip_index: number;
            /** First Frame */
            first_frame: number;
            /** Fps */
            fps: number;
            /** Frames */
            frames: number;
            /** Machine */
            machine: string;
            /** Source Id */
            source_id: string | null;
            /** Source Type */
            source_type: ("model3d" | "image") | null;
            /** State */
            state: string;
            /** Triggers */
            triggers: string[];
        };
        /** MotionClip */
        MotionClip: {
            /** Duration Ms */
            duration_ms: number;
            /** Keyframe Count */
            keyframe_count: number;
            /** Keyframes Ms */
            keyframes_ms: number[];
            /** Markers */
            markers: components["schemas"]["AnimationMarker"][];
            /** Name */
            name: string;
            /** Nodes */
            nodes: string[];
        };
        /** MotionEvent */
        MotionEvent: {
            /** Clip */
            clip?: string | null;
            /** Event */
            event: string;
            /**
             * Marker
             * @default unlinked
             * @enum {string}
             */
            marker?: "unlinked" | "matched" | "mismatch";
            /** Seq */
            seq: number;
            /** Target */
            target?: string | null;
            /** Time Ms */
            time_ms?: number | null;
        };
        /** MotionExample */
        MotionExample: {
            /** Expected Revision */
            expected_revision: string;
            /** Values */
            values?: {
                [key: string]: number;
            };
        };
        /** Node */
        Node: {
            /**
             * Collapsed
             * @default false
             */
            collapsed?: boolean;
            /** Data */
            data: {
                [key: string]: unknown;
            };
            evidence?: components["schemas"]["NodeEvidence"] | null;
            exec?: components["schemas"]["Exec"] | null;
            frame?: components["schemas"]["AnnotationFrame"] | null;
            /**
             * Group Collapsed
             * @default false
             */
            group_collapsed?: boolean;
            /** Id */
            id: string;
            /** Layout Group */
            layout_group?: string | null;
            /** Name */
            name: string;
            /** Source Key */
            source_key?: string | null;
            /** Synced */
            synced?: {
                [key: string]: unknown;
            } | null;
            /**
             * Type
             * @enum {string}
             */
            type: "game" | "params" | "entity" | "level" | "rule" | "note" | "text" | "image" | "video" | "model3d" | "effect" | "blockout" | "component" | "page" | "audio" | "playtest" | "input" | "animation";
            /** X */
            x: number;
            /** Y */
            y: number;
        };
        /** NodeEvidence */
        NodeEvidence: {
            /** Run Id */
            run_id: string;
            /** Task Ids */
            task_ids?: string[];
        };
        /** ObservedRange */
        ObservedRange: {
            /** Max */
            max: number;
            /** Min */
            min: number;
        };
        /** OnboardingStatus */
        OnboardingStatus: {
            /** Completed */
            completed: boolean;
            /** Required */
            required: boolean;
        };
        /** OrderAction */
        OrderAction: {
            /**
             * Action
             * @enum {string}
             */
            action: "query" | "close" | "refund" | "refund-query";
        };
        /** OutputIn */
        OutputIn: {
            /** Asset Id */
            asset_id: string;
            /** Slot */
            slot: string;
        };
        /** PackSkillToggle */
        PackSkillToggle: {
            /** Enabled */
            enabled: boolean;
            /** Ids */
            ids: string[];
        };
        /** PageExportIn */
        PageExportIn: {
            layout: components["schemas"]["PageLayout"];
            /**
             * Overwrite
             * @default false
             */
            overwrite?: boolean;
            /** Revisions */
            revisions?: {
                [key: string]: string;
            };
        };
        /** PageIn */
        PageIn: {
            layout: components["schemas"]["PageLayout"];
        };
        /** PageLayout */
        PageLayout: {
            /**
             * Background
             * @default #101018
             */
            background?: string;
            screen?: components["schemas"]["ScreenSize"];
            /** Slots */
            slots?: components["schemas"]["PageSlot"][];
            /**
             * Slug
             * @default main
             */
            slug?: string;
            /**
             * Title
             * @default
             */
            title?: string;
        };
        /** PageSlot */
        PageSlot: {
            /** Component Id */
            component_id: string;
            /** Fit */
            fit?: ("scale" | "stretch") | null;
            /** Height */
            height: number;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Params */
            params?: {
                [key: string]: components["schemas"]["JsonValue"];
            };
            /** Width */
            width: number;
            /** X */
            x: number;
            /** Y */
            y: number;
        };
        /** PairIn */
        PairIn: {
            /** Code */
            code: string;
        };
        /** ParameterEdit */
        ParameterEdit: {
            /** Id */
            id: string;
            /** Value */
            value: number;
        };
        /**
         * PartArray
         * @description Linear repetition along an offset in the part's local axes (fence posts, windows, teeth).
         */
        PartArray: {
            /** Count */
            count: number;
            /** Offset */
            offset: [
                number,
                number,
                number
            ];
        };
        /** PartChange */
        PartChange: {
            /** Covers */
            covers?: string | null;
            /** Id */
            id: string;
            /**
             * Role
             * @enum {string}
             */
            role: "unassigned" | "body" | "head" | "hair" | "inner" | "outer" | "socks" | "shoes" | "accessory";
            transform?: components["schemas"]["PartTransform"] | null;
        };
        /** PartsIn */
        PartsIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Parts */
            parts: components["schemas"]["PartChange"][];
            /** Request Id */
            request_id: string;
            /** Source Asset Id */
            source_asset_id: string;
            /**
             * Stage
             * @constant
             */
            stage: "materials";
            /** Version Id */
            version_id: string;
        };
        /** PartTransform */
        PartTransform: {
            /** Offset */
            offset: [
                number,
                number,
                number
            ];
            /** Rotation */
            rotation: [
                number,
                number,
                number
            ];
            /** Scale */
            scale: number;
        };
        /** PerformanceComparison */
        PerformanceComparison: {
            /** Baseline Revision */
            baseline_revision?: string | null;
            /** Baseline Url */
            baseline_url?: string | null;
            /** Comparable */
            comparable: boolean;
            /** P95 Delta Ms */
            p95_delta_ms?: number | null;
            /** Reasons */
            reasons: string[];
        };
        /** Ping */
        Ping: {
            /**
             * Type
             * @constant
             */
            type: "ping";
        };
        /** PixelEffectSheet */
        PixelEffectSheet: {
            /** Columns */
            columns: number;
            composition?: components["schemas"]["EffectComposition"] | null;
            /**
             * Dimension
             * @default 2d
             * @enum {string}
             */
            dimension?: "2d" | "3d";
            /** Effect Id */
            effect_id: string;
            feedback?: components["schemas"]["ShieldFeedback"] | null;
            /**
             * Format
             * @default pixelfx-spritesheet
             * @constant
             */
            format?: "pixelfx-spritesheet";
            /**
             * Fps
             * @default 30
             * @constant
             */
            fps?: 30;
            /** Frame Height */
            frame_height: number;
            /** Frame Width */
            frame_width: number;
            /** Frames */
            frames: number;
            /** Loop */
            loop: boolean;
            /** Name */
            name: string;
            options?: components["schemas"]["EffectOptions"];
            /** Origin */
            origin: [
                number,
                number
            ];
            /** Preview Frame */
            preview_frame?: number | null;
            /** Reference Effect Id */
            reference_effect_id?: string | null;
            /**
             * Style
             * @default pixel
             * @enum {string}
             */
            style?: "pixel" | "smooth";
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
        };
        /** PlanDecisionIn */
        PlanDecisionIn: {
            /**
             * Action
             * @enum {string}
             */
            action: "approve" | "revise";
            /** Answers */
            answers?: {
                [key: string]: number;
            };
            /**
             * Feedback
             * @default
             */
            feedback?: string;
            /** Review Hash */
            review_hash?: string | null;
        };
        /** PlanIn */
        PlanIn: {
            /** Model Policy */
            model_policy?: ("fast" | "balanced" | "quality") | null;
            previous?: components["schemas"]["BlockoutScene"] | null;
            /** Prompt */
            prompt: string;
        };
        /** PlayAssertion */
        PlayAssertion: {
            /**
             * Area
             * @enum {string}
             */
            area: "start" | "controls" | "progress" | "ending" | "restart" | "layout" | "feedback";
            /**
             * Operator
             * @default equals
             * @enum {string}
             */
            operator?: "equals" | "not_equals" | "greater_than" | "less_than" | "contains" | "changed" | "unchanged";
            /**
             * Path
             * @description state 的点分隔字段，或 event 的已确认事件名；text 忽略此字段
             * @default phase
             */
            path?: string;
            /**
             * Source
             * @default state
             * @enum {string}
             */
            source?: "state" | "text" | "event";
            /** Value */
            value?: string | number | boolean | null;
        };
        /** PlayScenario */
        PlayScenario: {
            /** @description 在独立页面复测音乐与事件音的统一静音和恢复 */
            audio_check?: components["schemas"]["AudioCheck"] | null;
            /**
             * Device
             * @default desktop
             * @enum {string}
             */
            device?: "desktop" | "mobile";
            /**
             * Entry
             * @description 相对工程根目录的 HTML 入口；可指定打包产物 standalone.html
             * @default index.html
             */
            entry?: string;
            /**
             * Height
             * @description 可选视口高度；默认桌面900、手机844
             */
            height?: number | null;
            /** Name */
            name: string;
            /** @description 可选：录制操作过程的画面变化与帧时间，供 review_playtest(mode=temporal) 检查闪烁、跳变、卡顿和过渡；不录则留空 */
            record?: components["schemas"]["RecordOptions"] | null;
            /**
             * Seed
             * @description 可选随机种子，仅用于受控视觉回归；不保证动画或物理时序一致
             */
            seed?: number | null;
            /**
             * Standalone
             * @description 只提供入口 HTML 文件，用于检查单文件产物是否仍依赖工程中的其他文件
             * @default false
             */
            standalone?: boolean;
            /** Steps */
            steps: components["schemas"]["PlayStep"][];
            /** @description 仅供支持 __ruojingVisualCheckpoint 的可控项目固定场景/状态/镜头/时点；需 seed，不可用作真实操作验收证据 */
            visual_setup?: components["schemas"]["VisualSetup"] | null;
            /**
             * Width
             * @description 可选视口宽度；默认桌面1440、手机390
             */
            width?: number | null;
        };
        /** PlayStep */
        PlayStep: {
            /**
             * Action
             * @enum {string}
             */
            action: "inspect" | "click" | "key" | "touch" | "wait";
            /**
             * Allow Blocked
             * @description 仅负向输入检查：搭配 selector 与 state/unchanged 断言；目标不可交互时记录阻止原因，不派发输入，也不算实际操作成功
             * @default false
             */
            allow_blocked?: boolean;
            /**
             * At Ms
             * @description 仅 key/click/touch 且不带 hold 或 allow_blocked 时可定时。首个定时输入填 0，后续填相对该次按下严格递增的毫秒数。实时时钟，迟到不回拨。
             */
            at_ms?: number | null;
            /**
             * Burst
             * @description 本步操作后连续抓取四帧并生成拼图，每条路线至多一组
             * @default false
             */
            burst?: boolean;
            /**
             * Button
             * @description click 使用的鼠标键；right 按住 duration_ms 后松开
             * @default left
             * @enum {string}
             */
            button?: "left" | "right";
            /**
             * Capture
             * @default false
             */
            capture?: boolean;
            /**
             * Duration Ms
             * @default 150
             */
            duration_ms?: number;
            /** End X */
            end_x?: number | null;
            /** End Y */
            end_y?: number | null;
            expect?: components["schemas"]["Expectation"] | null;
            /**
             * Framing
             * @description 仅 capture=true：检查此刻需要入镜的目标 ID。读取 __ruojingFraming(id) 投影点，仅供对照截图，不判遮挡或玩法成败
             */
            framing?: string[];
            /**
             * Hold
             * @description key/click/wait 期间同时按住的键，键名同 key；先按下约 0.1 秒再执行本步，结束后松开。用于边移动边闪避、按住格挡时移动、Shift 冲刺
             */
            hold?: string[];
            /**
             * Key
             * @description ArrowLeft/Right/Up/Down、Space、Enter、Escape、ShiftLeft、KeyA 至 KeyZ 或 Digit0 至 Digit9
             * @default Enter
             */
            key?: string;
            /** Label */
            label: string;
            /**
             * Purpose
             * @description 成品验收证据标签。core、peak、climax 是局内动作或状态，其他标签用于实测音频
             */
            purpose?: ("core" | "peak" | "climax" | "mute" | "muted_core" | "unmute") | null;
            /**
             * Selector
             * @description click/touch 定位唯一可交互的 CSS 匹配目标；多个可交互目标须进一步限定；Canvas 使用坐标
             * @default
             */
            selector?: string;
            /**
             * Selector Index
             * @description 多个可交互匹配时显式选择索引，从 0 开始；默认必须唯一。优先使用明确 id
             */
            selector_index?: number | null;
            /**
             * X
             * @default 0
             */
            x?: number;
            /**
             * Y
             * @default 0
             */
            y?: number;
        };
        /** PluginInput */
        PluginInput: {
            /** Canvas */
            canvas?: components["schemas"]["CanvasPreset"][];
            /** Description */
            description: string;
            /**
             * Host Api Version
             * @default 1
             */
            host_api_version?: number;
            /** Mcp Servers */
            mcp_servers?: components["schemas"]["PluginToolServer"][];
            /** Name */
            name: string;
            /** Panels */
            panels?: components["schemas"]["PluginPanel"][];
            /** Project Types */
            project_types?: components["schemas"]["PluginProjectType"][];
            /** Skills */
            skills?: components["schemas"]["SkillInput"][];
            /**
             * Version
             * @default 1.0.0
             */
            version?: string;
        };
        /** PluginPanel */
        PluginPanel: {
            /** Html */
            html: string;
            /** Key */
            key: string;
            /** Name */
            name: string;
        };
        /** PluginProjectType */
        PluginProjectType: {
            /**
             * Dimension
             * @default 2d
             * @enum {string}
             */
            dimension?: "2d" | "3d";
            /** Engine */
            engine: string;
            /** Files */
            files: {
                [key: string]: string;
            };
            /** Key */
            key: string;
            /** Name */
            name: string;
        };
        /** PluginToggle */
        PluginToggle: {
            /** Enabled */
            enabled: boolean;
            /** Expected Version */
            expected_version: number;
        };
        /**
         * PluginToolServer
         * @description Connections require the creator to enable them in the existing MCP settings.
         */
        PluginToolServer: {
            /** Args */
            args?: string[];
            /**
             * Command
             * @default
             */
            command?: string;
            /** Description */
            description: string;
            /**
             * Enabled
             * @default false
             * @constant
             */
            enabled?: false;
            /** Env */
            env?: {
                [key: string]: string;
            };
            /** Expected Version */
            expected_version?: number | null;
            /** Headers */
            headers?: {
                [key: string]: string;
            };
            /** Name */
            name: string;
            /** Roles */
            roles?: string[];
            /**
             * Transport
             * @default http
             * @enum {string}
             */
            transport?: "http" | "stdio";
            /**
             * Trusted
             * @default false
             * @constant
             */
            trusted?: false;
            /**
             * Url
             * @default
             */
            url?: string;
        };
        /** PointEntry */
        PointEntry: {
            /** At */
            at: number;
            /** Cached Tokens */
            cached_tokens?: number | null;
            /** Completion Tokens */
            completion_tokens?: number | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "credit" | "model";
            /** Model */
            model?: string | null;
            /** Points */
            points: number;
            /** Prompt Tokens */
            prompt_tokens?: number | null;
            /** Reference */
            reference: string;
            /** Run */
            run?: string | null;
        };
        /** PointPackage */
        PointPackage: {
            /** Id */
            id: string;
            /** Points */
            points: number;
            /** Price Cents */
            price_cents: number;
        };
        /** Pong */
        Pong: {
            /**
             * Type
             * @constant
             */
            type: "pong";
        };
        /** PosterIn */
        PosterIn: {
            cover: components["schemas"]["CoverChoice"];
            /** Expected Revision */
            expected_revision: string;
            /** Params */
            params?: {
                [key: string]: boolean | number | string;
            };
            /**
             * Tagline
             * @default
             */
            tagline?: string;
            /** Template */
            template: string;
            /** Title */
            title: string;
        };
        /** PostIn */
        PostIn: {
            /** Description */
            description: string;
            /** Project Id */
            project_id: string;
            /** Tags */
            tags?: string[];
            /** Title */
            title: string;
        };
        /** PostPatchIn */
        PostPatchIn: {
            /** Description */
            description?: string | null;
            /** Project Id */
            project_id?: string | null;
            /** Tags */
            tags?: string[] | null;
            /** Title */
            title?: string | null;
        };
        /** PreviewIn */
        PreviewIn: {
            /** Expected Revision */
            expected_revision?: string | null;
            /** Node Ids */
            node_ids: string[];
        };
        /** ProductFields */
        ProductFields: {
            /**
             * Description
             * @default
             */
            description?: string;
            /** Price Cents */
            price_cents: number;
            /** Support */
            support: string;
            /** Title */
            title: string;
        };
        /** ProductionIn */
        ProductionIn: {
            /** Known Revision */
            known_revision?: string | null;
            /**
             * Parameters Only
             * @default false
             */
            parameters_only?: boolean;
        };
        /** ProjectDetails */
        ProjectDetails: {
            /**
             * Description
             * @default
             */
            description?: string;
            /** Name */
            name: string;
        };
        /** ProjectExperienceGoal */
        ProjectExperienceGoal: {
            /** Created At */
            created_at: string;
            /** Created Revision */
            created_revision: string;
            /** Id */
            id: string;
            /** Locks */
            locks: components["schemas"]["GoalLock"][];
            /** Question */
            question: string;
        };
        /** ProjectFileIn */
        ProjectFileIn: {
            /** Path */
            path: string;
            /**
             * Tool
             * @enum {string}
             */
            tool: "blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other";
        };
        /** ProjectHubExport */
        ProjectHubExport: {
            /** Author */
            author: string;
            /** Description */
            description: string;
            /** Display Name */
            display_name: string;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "app" | "swarmskill";
            /** Slug */
            slug: string;
            /**
             * Version
             * @default 1.0.0
             */
            version?: string;
        };
        /** ProjectHubPublish */
        ProjectHubPublish: {
            /** Author */
            author: string;
            /**
             * Confirm
             * @constant
             */
            confirm: true;
            /** Description */
            description: string;
            /** Display Name */
            display_name: string;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "app" | "swarmskill";
            /** Market Url */
            market_url: string;
            /** Sha256 */
            sha256: string;
            /** Slug */
            slug: string;
            /**
             * Version
             * @default 1.0.0
             */
            version?: string;
            /**
             * Visibility
             * @enum {string}
             */
            visibility: "private" | "public";
        };
        /** ProjectIn */
        ProjectIn: {
            /**
             * Creation Stage
             * @default prototype
             * @enum {string}
             */
            creation_stage?: "prototype" | "refine" | "deliver";
            /**
             * Description
             * @default
             */
            description?: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /**
             * Engine
             * @enum {string}
             */
            engine: "godot" | "web" | "dsl" | "aot" | "wechat" | "android" | "cocos" | "unity" | "unreal";
            /** Name */
            name: string;
            /** Parent Directory */
            parent_directory?: string | null;
            /** Plugin Type */
            plugin_type?: string | null;
            /** Quality */
            quality?: ("low" | "medium" | "high" | "very_high" | "maximum" | "ultra") | null;
            /** Request Id */
            request_id?: string | null;
            validation_brief?: components["schemas"]["ValidationBrief"] | null;
        };
        /** ProjectOpen */
        ProjectOpen: {
            /**
             * Creation Stage
             * @default refine
             * @enum {string}
             */
            creation_stage?: "prototype" | "refine" | "deliver";
            /**
             * Description
             * @default
             */
            description?: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /** Directory */
            directory: string;
            /**
             * Engine
             * @enum {string}
             */
            engine: "godot" | "web" | "dsl" | "aot" | "wechat" | "android" | "cocos" | "unity" | "unreal";
            /** Name */
            name: string;
            /** Quality */
            quality?: ("low" | "medium" | "high" | "very_high" | "maximum" | "ultra") | null;
        };
        /** ProjectRecord */
        ProjectRecord: {
            /** Created At */
            created_at: string;
            /**
             * Creation Stage
             * @enum {string}
             */
            creation_stage?: "prototype" | "refine" | "deliver";
            /** Description */
            description: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /** Directory */
            directory?: string;
            /** Engine */
            engine: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Preview Url */
            preview_url: string | null;
            /**
             * Quality
             * @enum {string}
             */
            quality?: "low" | "medium" | "high" | "very_high" | "maximum" | "ultra";
            /**
             * Source
             * @enum {string}
             */
            source?: "created" | "existing";
            /** Updated At */
            updated_at: string;
            /** Workspace Path */
            workspace_path?: string | null;
        };
        /** ProportionIn */
        ProportionIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Height M */
            height_m: number;
            /** Offset */
            offset?: number[];
            /** Part Names */
            part_names?: string[];
            /** Request Id */
            request_id: string;
            /**
             * Scale
             * @default 1
             */
            scale?: number;
            /** Source Asset Id */
            source_asset_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Tool */
            tool?: ("web" | "blender") | null;
            /** Version Id */
            version_id: string;
        };
        /** PrototypeProject */
        PrototypeProject: {
            /** Created At */
            created_at: string;
            /**
             * Creation Stage
             * @enum {string}
             */
            creation_stage?: "prototype" | "refine" | "deliver";
            /** Description */
            description: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /** Director Source */
            director_source: {
                [key: string]: string;
            };
            /** Directory */
            directory?: string;
            /** Engine */
            engine: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Preview Url */
            preview_url: string | null;
            /**
             * Quality
             * @enum {string}
             */
            quality?: "low" | "medium" | "high" | "very_high" | "maximum" | "ultra";
            /**
             * Source
             * @enum {string}
             */
            source?: "created" | "existing";
            /** Updated At */
            updated_at: string;
            validation_brief: components["schemas"]["ValidationBrief"];
            /** Workspace Path */
            workspace_path?: string | null;
        };
        /** PublicationIn */
        PublicationIn: {
            cover?: components["schemas"]["CoverChoice"] | null;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Public Content Confirmed
             * @constant
             */
            public_content_confirmed: true;
            /**
             * Scope
             * @enum {string}
             */
            scope: "full" | "trial";
        };
        /** PublicPlayIn */
        PublicPlayIn: {
            /** Expected Url */
            expected_url: string;
            /**
             * Public Play Confirmed
             * @constant
             */
            public_play_confirmed: true;
        };
        /** Publish */
        Publish: {
            /**
             * Asset Id
             * @default
             */
            asset_id?: string;
            /** Author */
            author: string;
            /** Market Url */
            market_url: string;
            skill: components["schemas"]["SkillInput"];
            /** Slug */
            slug: string;
            /**
             * Version
             * @default 1.0.0
             */
            version?: string;
            /**
             * Version Desc
             * @default
             */
            version_desc?: string;
            /**
             * Visibility
             * @default public
             * @enum {string}
             */
            visibility?: "public" | "private";
        };
        /** RechargeInput */
        RechargeInput: {
            /** Package */
            package: string;
        };
        /** RechargeOrder */
        RechargeOrder: {
            /** Checkout Url */
            checkout_url?: string | null;
            /** Id */
            id: string;
            /** Package */
            package: string;
            /** Points */
            points: number;
            /** Price Cents */
            price_cents: number;
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "paid" | "closed";
        };
        /** RecommendEffectsIn */
        RecommendEffectsIn: {
            /** Context */
            context: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /** Presets */
            presets: components["schemas"]["EffectPreset"][];
            /** Project Id */
            project_id?: string | null;
        };
        /** RecordedBaselineIn */
        RecordedBaselineIn: {
            /**
             * Device
             * @default desktop
             * @enum {string}
             */
            device?: "desktop" | "mobile";
            /** Events */
            events: components["schemas"]["RecordedEvent"][];
            expect?: components["schemas"]["Expectation"] | null;
            /** Expected Revision */
            expected_revision: string;
            /** Final State */
            final_state?: {
                [key: string]: unknown;
            } | null;
            /** Height */
            height?: number | null;
            /** Initial State */
            initial_state?: {
                [key: string]: unknown;
            } | null;
            /** Name */
            name: string;
            /** Replace Expected Revision */
            replace_expected_revision?: number | null;
            /** Replace Id */
            replace_id?: string | null;
            /** Seed */
            seed?: number | null;
            /** Width */
            width?: number | null;
        };
        /** RecordedDeviceReview */
        RecordedDeviceReview: {
            /** Device */
            device: string;
            /** Passed */
            passed: boolean;
            /** Recorded At */
            recorded_at: string;
            /** Steps */
            steps: string;
        };
        /** RecordedEvent */
        RecordedEvent: {
            /**
             * Code
             * @default
             */
            code?: string;
            /**
             * Duration Ms
             * @default 150
             */
            duration_ms?: number;
            /**
             * Kind
             * @enum {string}
             */
            kind: "key" | "click" | "touch" | "wait";
            /**
             * Selector
             * @default
             */
            selector?: string;
            /** State */
            state?: {
                [key: string]: unknown;
            } | null;
            /**
             * T
             * @default 0
             */
            t?: number;
            /**
             * X
             * @default 0
             */
            x?: number;
            /**
             * Y
             * @default 0
             */
            y?: number;
        };
        /** RecordOptions */
        RecordOptions: {
            /**
             * Fps
             * @description 每秒最多保存的录制帧数；画面不变时不重复保存
             * @default 8
             */
            fps?: number;
            /**
             * Max Seconds
             * @description 从第一步操作开始最多录制的秒数，超出部分不录
             * @default 20
             */
            max_seconds?: number;
        };
        /** RedQueueGroup */
        RedQueueGroup: {
            /** Assigned Role */
            assigned_role: string;
            /** Instructions */
            instructions: string;
            /** Items */
            items: components["schemas"]["RedQueueItem"][];
            /** Original Roles */
            original_roles: string[];
        };
        /** RedQueueItem */
        RedQueueItem: {
            /** Item Id */
            item_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "failed" | "unverified" | "stale";
            /** Summary */
            summary: string;
        };
        /** RegressionIn */
        RegressionIn: {
            /** Expected Revision */
            expected_revision: string;
        };
        /** RelativeTarget */
        RelativeTarget: {
            /** Distance */
            distance: number;
            /** Dx */
            dx: number;
            /** Dy */
            dy: number;
            /** Index */
            index: number;
        };
        /** ReleaseIn */
        ReleaseIn: {
            cover?: components["schemas"]["CoverChoice"] | null;
            /** Expected Revision */
            expected_revision: string;
            /** Public Content Confirmed */
            public_content_confirmed: boolean;
            /** Scope */
            scope: string;
        };
        /** RemixEffectIn */
        RemixEffectIn: {
            /**
             * Context
             * @default
             */
            context?: string;
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            preset: components["schemas"]["EffectPreset"];
            /** Project Id */
            project_id?: string | null;
            /** Prompt */
            prompt: string;
        };
        /** Removed */
        Removed: {
            /** Id */
            id?: string | null;
            /** Name */
            name: string;
            /**
             * Summary
             * @default
             */
            summary?: string;
            /**
             * Type
             * @enum {string}
             */
            type: "game" | "params" | "entity" | "level" | "rule" | "note" | "text" | "image" | "video" | "model3d" | "effect" | "blockout" | "component" | "page" | "audio" | "playtest" | "input" | "animation";
        };
        /** RenderRowIn */
        RenderRowIn: {
            /** Frames */
            frames: string[];
            /**
             * Loop
             * @default true
             */
            loop?: boolean;
            /** Name */
            name: string;
        };
        /** RenderSequenceIn */
        RenderSequenceIn: {
            /**
             * Anchor
             * @default [
             *       0.5,
             *       1
             *     ]
             */
            anchor?: [
                number,
                number
            ];
            /** Animations */
            animations: components["schemas"]["RenderRowIn"][];
            /** Expected Revision */
            expected_revision: number;
            /** Fps */
            fps: number;
            /**
             * Renderer
             * @enum {string}
             */
            renderer: "ue" | "unity" | "blender" | "other";
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @constant
             */
            stage: "animation";
            /** Version Id */
            version_id: string;
            /**
             * View
             * @enum {string}
             */
            view: "front" | "side" | "three_quarter" | "turntable";
        };
        /** RepairIn */
        RepairIn: {
            /** Clips */
            clips?: {
                [key: string]: number;
            };
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /** Source Asset Id */
            source_asset_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Tool */
            tool?: ("blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other") | null;
            /** Version Id */
            version_id: string;
        };
        /** RepairSlot */
        RepairSlot: {
            /** Expected Revision */
            expected_revision: string;
            /** Report Id */
            report_id: string;
        };
        /** ResolveInput */
        ResolveInput: {
            /**
             * Action
             * @enum {string}
             */
            action: "use_source" | "keep_local" | "resume";
            /** Expected Version */
            expected_version: number;
            /** Path */
            path: string;
        };
        /** ResourceGrant */
        ResourceGrant: {
            /** Expires In */
            expires_in: number;
            /** Url */
            url: string;
        };
        /** ResourceIn */
        ResourceIn: {
            /** Path */
            path: string;
        };
        /** ResumeIn */
        ResumeIn: {
            /** Max Run Tokens */
            max_run_tokens?: number | null;
            /** Resolutions */
            resolutions?: components["schemas"]["CallResolution"][];
            /** Stage Tokens */
            stage_tokens?: {
                [key: string]: number;
            };
        };
        /** ResyncFrame */
        ResyncFrame: {
            /** Agent */
            agent: string | null;
            /** Data */
            data: {
                [key: string]: unknown;
            };
            /** Project Id */
            project_id: string | null;
            /** Run Id */
            run_id: string | null;
            /** Seq */
            seq: number;
            /** Task Id */
            task_id: string | null;
            /** Ts */
            ts: string;
            /**
             * Type
             * @constant
             */
            type: "connection.resync";
        };
        /** RetryIn */
        RetryIn: {
            /**
             * Acknowledge Uncertain
             * @default false
             */
            acknowledge_uncertain?: boolean;
            /** Request Id */
            request_id: string;
        };
        /** ReuseProjectAsset */
        ReuseProjectAsset: {
            /** Asset Id */
            asset_id: string;
            /** Expected Sha256 */
            expected_sha256: string;
            /** Source Project Id */
            source_project_id: string;
        };
        /** RoutePoint */
        RoutePoint: {
            /** X */
            x: number;
            /** Y */
            y: number;
        };
        /** RuleChangeIn */
        RuleChangeIn: {
            /**
             * Action
             * @enum {string}
             */
            action: "replace" | "withdraw" | "ignore";
            /** Proposal Id */
            proposal_id: string;
            /** Replacement */
            replacement?: string | null;
            /** Source Quote */
            source_quote?: string | null;
        };
        /** RuleComparison */
        RuleComparison: {
            /** Limit */
            limit: number;
            /**
             * Operator
             * @enum {string}
             */
            operator: "<" | "<=" | ">" | ">=" | "==" | "===" | "!=" | "!==";
            /** Reversed */
            reversed: boolean;
        };
        /** RuleLocation */
        RuleLocation: {
            /** Column */
            column: number;
            comparison: components["schemas"]["RuleComparison"] | null;
            /**
             * Kind
             * @enum {string}
             */
            kind: "declaration" | "read";
            /** Line */
            line: number;
            /** Path */
            path: string;
        };
        /** RuleRoute */
        RuleRoute: {
            /** Actions */
            actions: (string | {
                [key: string]: string | boolean | number | null;
            })[];
            /** Expect */
            expect: {
                [key: string]: string | boolean | number | null;
            };
            /** Name */
            name: string;
            /** Repetitions */
            repetitions?: number[] | null;
        };
        /** RuleSource */
        RuleSource: {
            /**
             * Factor
             * @enum {integer}
             */
            factor: 1 | 1000;
            /** Sites */
            sites: components["schemas"]["RuleLocation"][];
            /**
             * Slot
             * @enum {string}
             */
            slot: "lift" | "gravity" | "vx" | "hp" | "power" | "armor" | "interval" | "delay" | "stock" | "cost" | "uses";
            /** Symbol */
            symbol: string;
            tuning: components["schemas"]["TuningParameter"] | null;
            /** Value */
            value: number;
        };
        /** RuleSuite */
        RuleSuite: {
            /** Criterion Id */
            criterion_id?: string | null;
            /**
             * Environment
             * @description 使用 RJ-Env v1，断言读取完整观测对象
             */
            environment?: "rj-env" | null;
            /** Routes */
            routes: components["schemas"]["RuleRoute"][];
            /** Seed */
            seed: number;
            /**
             * Step Seconds
             * @description RJ-Env 的固定步长，默认 1/60 秒
             */
            step_seconds?: number | null;
        };
        /** RunCharge */
        RunCharge: {
            /** At */
            at: number;
            /** Calls */
            calls: number;
            /** Run */
            run: string;
            /** Spent */
            spent: number;
        };
        /** RunCharges */
        RunCharges: {
            /** Calls */
            calls: number;
            /** Entries */
            entries: components["schemas"]["PointEntry"][];
            /** Spent */
            spent: number;
        };
        /** RunInput */
        RunInput: {
            /** Attachments */
            attachments?: components["schemas"]["AttachmentIn"][];
            /** Conversation Id */
            conversation_id?: string | null;
            /** Creation Stage */
            creation_stage?: ("prototype" | "refine" | "deliver") | null;
            /** Expert Roles */
            expert_roles?: string[] | null;
            /** Feedback Id */
            feedback_id?: string | null;
            /**
             * Full Access Confirmed
             * @default false
             */
            full_access_confirmed?: boolean;
            /** Game Wiki Enabled */
            game_wiki_enabled?: boolean | null;
            /** Game Wiki Revision */
            game_wiki_revision?: string | null;
            generation_options?: components["schemas"]["GenerationOptions"] | null;
            /**
             * Goal Mode
             * @default false
             */
            goal_mode?: boolean;
            /**
             * Harness Id
             * @default default
             */
            harness_id?: string;
            /**
             * Knowledge Enabled
             * @default true
             */
            knowledge_enabled?: boolean;
            /** Max Run Tokens */
            max_run_tokens?: number | null;
            /**
             * Mode
             * @default team
             * @enum {string}
             */
            mode?: "agent" | "auto" | "team" | "expert";
            /**
             * Permission Mode
             * @default auto
             * @enum {string}
             */
            permission_mode?: "ask" | "auto" | "full";
            /** Production Route */
            production_route?: ("auto" | "engine" | "html" | "blender") | null;
            /** Prompt */
            prompt: string;
            /** Quality */
            quality?: ("low" | "medium" | "high" | "very_high" | "maximum" | "ultra") | null;
            /** Queue After Run Id */
            queue_after_run_id?: string | null;
            /**
             * Review Plan
             * @default false
             */
            review_plan?: boolean;
            /** Role */
            role?: string | null;
            /**
             * Runtime
             * @default native
             * @enum {string}
             */
            runtime?: "native" | "codex" | "claude_code" | "jiuwenswarm" | "deepseek_harness";
            /** Skill Ids */
            skill_ids?: string[] | null;
            /** Skill Inputs */
            skill_inputs?: components["schemas"]["SkillFormInput"][];
            /** Team Id */
            team_id?: string | null;
            /** Tool Profile */
            tool_profile?: "dsl_repair" | null;
            validation_brief?: components["schemas"]["ValidationBrief"] | null;
            /**
             * Workflow
             * @default auto
             * @enum {string}
             */
            workflow?: "auto" | "direct" | "default" | "custom";
            /** Workflow Steps */
            workflow_steps?: ("design" | "model" | "viewer" | "audio")[];
        };
        /** RuntimeContract */
        RuntimeContract: {
            /** Description */
            description: string;
            /** Label */
            label: string;
            /** Modes */
            modes: ("agent" | "auto" | "team" | "expert")[];
            /** Permissions */
            permissions: ("ask" | "auto" | "full")[];
            /** Run Budget */
            run_budget: boolean;
        };
        /** RuntimeExportIn */
        RuntimeExportIn: {
            /**
             * Existing Only
             * @default false
             */
            existing_only?: boolean;
            /** Expected Revision */
            expected_revision: string;
            /** Game Id */
            game_id: string;
        };
        /** ChangeIn */
        ruojing__canvas_api__ChangeIn: {
            /** Anchor */
            anchor: string;
            /** File */
            file: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "number" | "boolean";
            /** Value */
            value: boolean | number;
        };
        /** StartIn */
        ruojing__canvas_workflows__StartIn: {
            /** Expected Revision */
            expected_revision?: string | null;
            /** Node Ids */
            node_ids: string[];
            /** Request Id */
            request_id: string;
        };
        /** ChangeIn */
        ruojing__character_workflow__ChangeIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Version Id */
            version_id: string;
        };
        /** RestoreIn */
        ruojing__character_workflow__RestoreIn: {
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Version Id */
            version_id: string;
        };
        /** StartIn */
        ruojing__character_workflow__StartIn: {
            /** Evidence Asset Id */
            evidence_asset_id?: string | null;
            /** Expected Revision */
            expected_revision: number;
            /**
             * Feedback
             * @default
             */
            feedback?: string;
            /**
             * Intent
             * @default produce
             * @enum {string}
             */
            intent?: "produce" | "edit";
            /**
             * Method
             * @default
             */
            method?: string;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Target Slots */
            target_slots?: string[];
            /** Version Id */
            version_id: string;
        };
        /** RestoreIn */
        ruojing__history_api__RestoreIn: {
            /** Expected Revision */
            expected_revision: string;
        };
        /** SaleStatus */
        SaleStatus: {
            /** Active */
            active: boolean;
            /** Product Id */
            product_id: string;
        };
        /** SaveExperiment */
        SaveExperiment: {
            /** Boundary */
            boundary: string;
            /** Change */
            change: string;
            /** Context */
            context: string;
            /** Expected Revision */
            expected_revision: string;
            /** Feedback Id */
            feedback_id?: string | null;
            /** Finding */
            finding: string;
            /** Problem */
            problem: string;
            /** Request Id */
            request_id: string;
            /**
             * Shared
             * @default false
             */
            shared?: boolean;
            /** Ticket */
            ticket?: string | null;
            /**
             * Verdict
             * @enum {string}
             */
            verdict: "helped" | "neutral" | "hurt" | "unclear";
        };
        /** SaveIn */
        SaveIn: {
            doc: components["schemas"]["CanvasDoc"];
            /** Expected Revision */
            expected_revision?: string | null;
            /** Expected Source Revision */
            expected_source_revision?: string | null;
        };
        /** SaveTuning */
        SaveTuning: {
            /** Expected Revision */
            expected_revision: string;
            /** Values */
            values: {
                [key: string]: number;
            };
        };
        /** ScheduleInput */
        ScheduleInput: {
            /**
             * Interval Seconds
             * @default 0
             */
            interval_seconds?: number;
            /**
             * Max Runs
             * @default 1
             */
            max_runs?: number;
            /** Name */
            name: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            task: components["schemas"]["RunInput"];
        };
        /** SchedulePatch */
        SchedulePatch: {
            /** Enabled */
            enabled: boolean;
            /** Expected Version */
            expected_version: number;
        };
        /** Score */
        Score: {
            /** Score */
            score: number;
        };
        /** ScreenSize */
        ScreenSize: {
            /**
             * Height
             * @default 667
             */
            height?: number;
            /**
             * Preset
             * @default phone-portrait
             */
            preset?: string;
            /**
             * Width
             * @default 375
             */
            width?: number;
        };
        /** Selection */
        Selection: {
            /** Asset Id */
            asset_id: string;
            /** Version */
            version: string;
        };
        /** Sensation */
        Sensation: {
            /** Action */
            action: string;
            /** Changed */
            changed: boolean;
            /** Gap Ms */
            gap_ms: number;
            /** Hold Ms */
            hold_ms: number;
            /** Novel */
            novel: boolean;
            /** Screen */
            screen: number;
            /** Sound */
            sound: boolean;
            /**
             * Via Memory
             * @default false
             */
            via_memory?: boolean;
        };
        /** Session */
        Session: {
            /**
             * Outcome
             * @enum {string}
             */
            outcome: "won" | "lost" | "unknown";
            /** Picture */
            picture: string;
            /**
             * Profile
             * @enum {string}
             */
            profile: "curious" | "calibrated" | "unsteady";
            /** Samples */
            samples: number;
            /** Seed */
            seed: number;
            /** Steps */
            steps: components["schemas"]["Sensation"][];
            /**
             * Stop
             * @enum {string}
             */
            stop: "budget" | "stuck";
        };
        /** ShieldFeedback */
        ShieldFeedback: {
            /**
             * Attachment
             * @enum {string}
             */
            attachment: "Chest" | "ShieldHand";
            /** Camera Shake */
            camera_shake: number;
            /**
             * Event
             * @enum {string}
             */
            event: "shield_hit" | "wave_blocked";
            /**
             * Sound
             * @enum {string}
             */
            sound: "crystal" | "metal" | "silent";
            /**
             * Version
             * @default 1
             * @constant
             */
            version?: 1;
            /** Volume Db */
            volume_db: number;
        };
        /**
         * SkillCapability
         * @description Skill 声明融合的外部 API 能力；支持内置能力与 mcp:服务(/工具)，不保存厂商密钥或私密地址。
         */
        SkillCapability: {
            /**
             * Fallback
             * @default
             */
            fallback?: string;
            /** Id */
            id: string;
            /**
             * Required
             * @default false
             */
            required?: boolean;
        };
        /** SkillFormInput */
        SkillFormInput: {
            /** Skill Id */
            skill_id: string;
            /** Values */
            values: {
                [key: string]: string;
            };
            /** Version */
            version: number;
        };
        /** SkillHubExport */
        SkillHubExport: {
            /** Author */
            author: string;
            skill: components["schemas"]["SkillInput"];
            /** Slug */
            slug: string;
            /**
             * Version
             * @default 1.0.0
             */
            version?: string;
        };
        /** SkillInput */
        SkillInput: {
            /**
             * Activation
             * @default on_demand
             * @enum {string}
             */
            activation?: "always" | "on_demand";
            /** Capabilities */
            capabilities?: components["schemas"]["SkillCapability"][];
            /** Description */
            description: string;
            /**
             * Enabled
             * @default true
             */
            enabled?: boolean;
            /** Engines */
            engines?: string[];
            /** Expected Version */
            expected_version?: number | null;
            /** Instructions */
            instructions: string;
            /** Name */
            name: string;
            /** Parameters */
            parameters?: components["schemas"]["SkillParameter"][];
            /** Roles */
            roles?: string[];
        };
        /** SkillMarketSettings */
        SkillMarketSettings: {
            /**
             * Api Key
             * @default
             */
            api_key?: string;
            /**
             * Base Url
             * @default https://agentichub.openjiuwen.com
             */
            base_url?: string;
            /**
             * Oauth Provider
             * @default gitcode
             * @enum {string}
             */
            oauth_provider?: "gitcode" | "github" | "agentos";
        };
        /** SkillParameter */
        SkillParameter: {
            /** Key */
            key: string;
            /** Label */
            label: string;
            /** Options */
            options?: string[];
        };
        /** SkillRestore */
        SkillRestore: {
            /** Expected Version */
            expected_version: number;
            /** Version */
            version: number;
        };
        /** SkillSelection */
        SkillSelection: {
            /** Id */
            id: string;
            /** Version */
            version: number;
        };
        /** SkillToggle */
        SkillToggle: {
            /** Enabled */
            enabled: boolean;
        };
        /** Solution */
        Solution: {
            /** Cost */
            cost: number;
            /** Route */
            route: string;
            /** Score */
            score: number;
            /** Waits */
            waits: number;
        };
        /** SourceFunction */
        SourceFunction: {
            author?: components["schemas"]["AuthorPosition"] | null;
            /** Calls */
            calls: number;
            /** Column */
            column: number;
            /** Displays Output */
            displays_output: boolean;
            /** Idle Calls */
            idle_calls: number;
            /** Input Event */
            input_event: string | null;
            /** Line */
            line: number;
            /** Path */
            path: string;
            /** References */
            references: components["schemas"]["SourcePosition"][];
            /** Symbol */
            symbol: string | null;
            /** Text */
            text: string;
            write_site: components["schemas"]["SourcePosition"] | null;
        };
        /** SourceInput */
        SourceInput: {
            /**
             * App Id
             * @default
             */
            app_id?: string;
            /**
             * App Secret
             * Format: password
             */
            app_secret?: string;
            /** Article Urls */
            article_urls?: string[];
            /**
             * Author Url
             * @default
             */
            author_url?: string;
            /**
             * Auto Publish
             * @default false
             */
            auto_publish?: boolean;
            /** Engines */
            engines?: string[];
            /**
             * Interval Seconds
             * @default 0
             */
            interval_seconds?: number;
            /**
             * Max Articles
             * @default 20
             */
            max_articles?: number;
            /** Name */
            name: string;
            /** Project Id */
            project_id?: string | null;
            /**
             * Provider
             * @default local
             * @enum {string}
             */
            provider?: "local" | "github" | "juejin" | "atomgit" | "feishu";
            /**
             * Ref
             * @default
             */
            ref?: string;
            /** Roles */
            roles?: string[];
            /**
             * Root Dir
             * @default
             */
            root_dir?: string;
            /**
             * Subdir
             * @default
             */
            subdir?: string;
            /** Tags */
            tags?: string[];
            /**
             * Token
             * Format: password
             */
            token?: string;
            /**
             * Url
             * @default
             */
            url?: string;
            /**
             * Use Enabled
             * @default true
             */
            use_enabled?: boolean;
        };
        /** SourceLocation */
        SourceLocation: {
            /** Column */
            column: number;
            /** File */
            file: string;
            /** Line */
            line: number;
            /** Symbol */
            symbol: string;
        };
        /** SourcePatch */
        SourcePatch: {
            /** App Id */
            app_id?: string | null;
            /** App Secret */
            app_secret?: string | null;
            /** Auto Publish */
            auto_publish?: boolean | null;
            /** Expected Version */
            expected_version: number;
            /** Interval Seconds */
            interval_seconds?: number | null;
            /** Token */
            token?: string | null;
            /** Use Enabled */
            use_enabled?: boolean | null;
        };
        /** SourcePosition */
        SourcePosition: {
            author?: components["schemas"]["AuthorPosition"] | null;
            /** Column */
            column: number;
            /** Line */
            line: number;
            /** Path */
            path: string;
            /** Text */
            text: string;
        };
        /** SpeechInput */
        SpeechInput: {
            /** Provider */
            provider?: ("fishaudio" | "minimax" | "volcengine" | "qwentts") | null;
            /**
             * Text
             * @description 要朗读的台词或旁白
             */
            text: string;
        };
        /** StageFunnelItem */
        StageFunnelItem: {
            /** Deaths */
            deaths: number;
            /** Exit Rate */
            exit_rate: number;
            /** Exited */
            exited: number;
            /** Reached */
            reached: number;
            /** Stage */
            stage: string;
        };
        /** StageResult */
        StageResult: {
            /** Evidence Urls */
            evidence_urls?: string[];
            /** Limitations */
            limitations?: string[];
            /** Outputs */
            outputs: components["schemas"]["OutputIn"][];
            project_file?: components["schemas"]["ProjectFileIn"] | null;
            /** Summary */
            summary: string;
            /** Tool */
            tool?: ("blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other") | null;
            /**
             * Working File
             * @default
             */
            working_file?: string;
        };
        /** StateWrite */
        StateWrite: {
            data: components["schemas"]["JsonValue"];
            /** Expected Revision */
            expected_revision: number;
        };
        /** SteeringIn */
        SteeringIn: {
            /** Attachment Refs */
            attachment_refs?: components["schemas"]["AttachmentIn"][];
            /**
             * Memory Scope
             * @default auto
             * @enum {string}
             */
            memory_scope?: "auto" | "run" | "project";
            /** Request Id */
            request_id: string;
            /** Target Task Id */
            target_task_id?: string | null;
            /**
             * Text
             * @default
             */
            text?: string;
            visual_decision?: components["schemas"]["VisualDecision"] | null;
        };
        /** SteeringUpdateIn */
        SteeringUpdateIn: {
            /** Memory Scope */
            memory_scope?: ("auto" | "run" | "project") | null;
            /** Text */
            text: string;
        };
        /** StrategyCounts */
        StrategyCounts: {
            /** Crashed */
            crashed: number;
            /** Lose */
            lose: number;
            /** Runs */
            runs: number;
            /** Unfinished */
            unfinished: number;
            /** Win */
            win: number;
        };
        /** Submission */
        Submission: {
            /** Attachments */
            attachments?: components["schemas"]["AttachmentIn"][];
            /**
             * Channel
             * @default web
             * @enum {string}
             */
            channel?: "web" | "cli" | "im" | "mcp";
            /** Conversation Id */
            conversation_id?: string | null;
            /** Creation Stage */
            creation_stage?: ("prototype" | "refine" | "deliver") | null;
            /** Expected Canvas Revision */
            expected_canvas_revision?: string | null;
            /** Expected Game Revision */
            expected_game_revision?: string | null;
            /** Expert Roles */
            expert_roles?: string[] | null;
            /** Feedback Id */
            feedback_id?: string | null;
            /**
             * Full Access Confirmed
             * @default false
             */
            full_access_confirmed?: boolean;
            /** Game Wiki Enabled */
            game_wiki_enabled?: boolean | null;
            /** Game Wiki Revision */
            game_wiki_revision?: string | null;
            generation_options?: components["schemas"]["GenerationOptions"] | null;
            /**
             * Goal Mode
             * @default false
             */
            goal_mode?: boolean;
            /**
             * Harness Id
             * @default default
             */
            harness_id?: string;
            /**
             * Knowledge Enabled
             * @default true
             */
            knowledge_enabled?: boolean;
            /** Max Run Tokens */
            max_run_tokens?: number | null;
            /**
             * Mode
             * @default team
             * @enum {string}
             */
            mode?: "agent" | "auto" | "team" | "expert";
            /**
             * Permission Mode
             * @default auto
             * @enum {string}
             */
            permission_mode?: "ask" | "auto" | "full";
            /** Production Route */
            production_route?: ("auto" | "engine" | "html" | "blender") | null;
            /** Prompt */
            prompt: string;
            /** Quality */
            quality?: ("low" | "medium" | "high" | "very_high" | "maximum" | "ultra") | null;
            /** Queue After Run Id */
            queue_after_run_id?: string | null;
            /** Request Id */
            request_id?: string | null;
            /**
             * Review Plan
             * @default false
             */
            review_plan?: boolean;
            /** Role */
            role?: string | null;
            /**
             * Runtime
             * @default native
             * @enum {string}
             */
            runtime?: "native" | "codex" | "claude_code" | "jiuwenswarm" | "deepseek_harness";
            /** Skill Ids */
            skill_ids?: string[] | null;
            /** Skill Inputs */
            skill_inputs?: components["schemas"]["SkillFormInput"][];
            /** Team Id */
            team_id?: string | null;
            /** Tool Profile */
            tool_profile?: "dsl_repair" | null;
            tuning_review?: components["schemas"]["TuningReview"] | null;
            validation_brief?: components["schemas"]["ValidationBrief"] | null;
            /**
             * Workflow
             * @default auto
             * @enum {string}
             */
            workflow?: "auto" | "direct" | "default" | "custom";
            /** Workflow Steps */
            workflow_steps?: ("design" | "model" | "viewer" | "audio")[];
        };
        /** SyncInput */
        SyncInput: {
            /** Expected Version */
            expected_version: number;
        };
        /** TeamInput */
        TeamInput: {
            /** Capabilities */
            capabilities?: string[];
            /** Description */
            description: string;
            /**
             * Enabled
             * @default true
             */
            enabled?: boolean;
            /**
             * Engine
             * @default web
             * @enum {string}
             */
            engine?: "godot" | "web" | "dsl" | "aot" | "wechat" | "android" | "cocos" | "unity" | "unreal";
            /** Expected Version */
            expected_version?: number | null;
            /**
             * Instructions
             * @default
             */
            instructions?: string;
            /** Members */
            members: components["schemas"]["TeamMember"][];
            /** Name */
            name: string;
            /** Skill Ids */
            skill_ids?: string[];
            /** Skill Presets */
            skill_presets?: string[];
        };
        /** TeamMember */
        TeamMember: {
            /**
             * Instructions
             * @default
             */
            instructions?: string;
            /** Role */
            role: string;
        };
        /** TelemetryContractSuggestion */
        TelemetryContractSuggestion: {
            /**
             * Category
             * @enum {string}
             */
            category: "experience" | "tuning";
            /** Suggested Criterion Description */
            suggested_criterion_description: string;
            /** Summary */
            summary: string;
            /** Title */
            title: string;
        };
        /** TelemetryEvent */
        TelemetryEvent: {
            /**
             * Consent
             * @constant
             */
            consent: true;
            /** Duration Seconds */
            duration_seconds?: number | null;
            /**
             * Event Type
             * @enum {string}
             */
            event_type: "stage_reach" | "stage_exit" | "death" | "session_end";
            /** Outcome */
            outcome?: ("win" | "lose" | "quit") | null;
            /** Stage */
            stage?: string | null;
            /** X */
            x?: number | null;
            /** Y */
            y?: number | null;
        };
        /** TelemetrySummary */
        TelemetrySummary: {
            /** Contract Suggestions */
            contract_suggestions: components["schemas"]["TelemetryContractSuggestion"][];
            /** Death Heatmap */
            death_heatmap: components["schemas"]["HeatmapCell"][];
            /** Funnel */
            funnel: components["schemas"]["StageFunnelItem"][];
            /** Post Id */
            post_id: string;
            /** Retention Days */
            retention_days: number;
            session_duration: components["schemas"]["DurationStats"];
            /** Total Events */
            total_events: number;
        };
        /** TemplateCreate */
        TemplateCreate: {
            /** Customizations */
            customizations?: components["schemas"]["Customization"][];
            /** Description */
            description: string;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Instructions
             * @default
             */
            instructions?: string;
            /** Name */
            name: string;
            /** Skills */
            skills?: components["schemas"]["SkillSelection"][];
            /** Source Version Id */
            source_version_id: string;
            /** Tags */
            tags?: string[];
        };
        /** TemplateQuery */
        TemplateQuery: {
            /**
             * Dimension
             * @enum {string}
             */
            dimension: "2d" | "3d";
            /** Prompt */
            prompt: string;
        };
        /** TemplateRemix */
        TemplateRemix: {
            /**
             * Changes
             * @default
             */
            changes?: string;
            /**
             * Include Skills
             * @default true
             */
            include_skills?: boolean;
            /** Name */
            name: string;
            /** Source Revision */
            source_revision?: string | null;
            /** Target Dimension */
            target_dimension?: ("2d" | "3d") | null;
            /** Target Engine */
            target_engine?: string | null;
            /** Theme */
            theme?: string | null;
            /** Tuning */
            tuning?: {
                [key: string]: number;
            };
            /** Values */
            values?: {
                [key: string]: string;
            };
        };
        /** TemplateSelection */
        TemplateSelection: {
            /** Expected Revision */
            expected_revision: string;
            /** Source Version Id */
            source_version_id: string;
        };
        /** TrailerIn */
        TrailerIn: {
            /** Evidence Id */
            evidence_id: string;
            /** Expected Revision */
            expected_revision: string;
        };
        /** TransitionResult */
        TransitionResult: {
            /** After */
            after: string | boolean | number;
            /** Count */
            count: number;
            /** Route */
            route: string;
            /** Step */
            step: number;
        };
        /** TrialFrame */
        TrialFrame: {
            /** Fields */
            fields: {
                [key: string]: string | number | boolean;
            };
            /** Passed */
            passed: number;
            /** Phase */
            phase: string;
            /** Picture */
            picture: string;
            /** Revision */
            revision: string;
            /** Total */
            total: number;
        };
        /** TrialPair */
        TrialPair: {
            /** Actions */
            actions: string[];
            after: components["schemas"]["TrialFrame"];
            before: components["schemas"]["TrialFrame"];
            /** Device */
            device: string;
            /** Differences */
            differences: string[];
            /** First Step */
            first_step: number | null;
            /** Route */
            route: string;
            /** Scenario Sha */
            scenario_sha: string;
            /** Seed */
            seed: number;
        };
        /** TrialRoute */
        TrialRoute: {
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Revision */
            revision: number;
        };
        /** TrialVersion */
        TrialVersion: {
            /** Id */
            id: string;
            /** Label */
            label: string;
            /** Revision */
            revision: string;
        };
        /** TrySlot */
        TrySlot: {
            /** Asset Id */
            asset_id?: string | null;
            /**
             * Capture
             * @default false
             */
            capture?: boolean;
            /** Expected Revision */
            expected_revision: string;
            /**
             * Record
             * @default false
             */
            record?: boolean;
            /** Slot */
            slot?: string | null;
        };
        /** TuningBinding */
        TuningBinding: {
            /** Expected */
            expected: number;
            /**
             * File
             * @constant
             */
            file: "tuning.json";
            /** Parameter */
            parameter: string;
        };
        /** TuningBindingQuery */
        TuningBindingQuery: {
            /**
             * File
             * @constant
             */
            file: "tuning.json";
            /** Parameter */
            parameter: string;
        };
        /** TuningChange */
        TuningChange: {
            /** Expected */
            expected: number;
            /**
             * File
             * @constant
             */
            file: "tuning.json";
            /** Id */
            id: string;
            /**
             * Kind
             * @constant
             */
            kind: "number";
            /** Parameter */
            parameter: string;
            /** Value */
            value: number;
        };
        /** TuningComparison */
        TuningComparison: {
            /** After */
            after: boolean;
            /** Before */
            before: boolean;
            /** Expression */
            expression: string;
        };
        /**
         * TuningDemo
         * @description Only the input trace crosses from a live preview into a four-way trial.
         */
        TuningDemo: {
            /** Events */
            events: components["schemas"]["RecordedEvent"][];
            /** Height */
            height: number;
            /** Seed */
            seed: number;
            /** Width */
            width: number;
        };
        /** TuningForecast */
        TuningForecast: {
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Checks */
            checks: components["schemas"]["ImpactCheck"][];
            /** Design */
            design: components["schemas"]["ImpactDesign"][];
            /** Proposed */
            proposed: {
                [key: string]: [
                    number,
                    number
                ];
            };
            /** Revision */
            revision: string;
            /** Rows */
            rows: components["schemas"]["ForecastRow"][];
            /** Warnings */
            warnings: string[];
        };
        /** TuningImpact */
        TuningImpact: {
            /** Baseline Count */
            baseline_count: number;
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Checks */
            checks: components["schemas"]["ImpactCheck"][];
            /** Decisions */
            decisions: components["schemas"]["ImpactDecision"][];
            /** Design */
            design: components["schemas"]["ImpactDesign"][];
            parameter: components["schemas"]["TuningParameter"];
            /** Proposed */
            proposed: number;
            /** Reads */
            reads: components["schemas"]["TuningRead"][];
            /** Revision */
            revision: string;
            /** Snapshot */
            snapshot: string;
            /** Warnings */
            warnings: string[];
        };
        /** TuningImpactRequest */
        TuningImpactRequest: {
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
            /** Parameter */
            parameter: string;
            /** Value */
            value: number;
        };
        /** TuningParameter */
        TuningParameter: {
            /** Id */
            id: string;
            /** Max */
            max: number;
            /** Min */
            min: number;
            /** Name */
            name: string;
            /** Step */
            step: number;
            /**
             * Unit
             * @default
             */
            unit?: string;
            /** Value */
            value: number;
        };
        /** TuningRead */
        TuningRead: {
            /** Column */
            column: number;
            comparison: components["schemas"]["TuningComparison"] | null;
            /** Fields */
            fields: string[];
            /** Line */
            line: number;
            /** Path */
            path: string;
            /** Rules */
            rules: string[];
        };
        /** TuningReview */
        TuningReview: {
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
            /** Parameter */
            parameter: string;
            /** Snapshot */
            snapshot: string;
            /** Value */
            value: number;
        };
        /** TuningRevision */
        TuningRevision: {
            /** Expected Revision */
            expected_revision: string;
        };
        /** TwinRequest */
        TwinRequest: {
            /** Expected Revision */
            expected_revision: string;
            /**
             * Profile
             * @enum {string}
             */
            profile: "curious" | "calibrated" | "unsteady";
            /**
             * Seed
             * @default 123
             */
            seed?: number;
            /**
             * Steps
             * @default 10
             */
            steps?: number;
        };
        /** TwinResult */
        TwinResult: {
            /**
             * @default {
             *       "action_holds": {},
             *       "actions": {},
             *       "gaps": [
             *         0,
             *         0,
             *         0,
             *         0,
             *         0
             *       ],
             *       "holds": [
             *         0,
             *         0,
             *         0,
             *         0,
             *         0
             *       ],
             *       "repeats": 0,
             *       "samples": 0
             *     }
             */
            habits?: components["schemas"]["Habits"];
            /** Revision */
            revision: string;
            /**
             * Rounds
             * @default 0
             */
            rounds?: number;
            /**
             * Screens
             * @default 0
             */
            screens?: number;
            /** Trials */
            trials?: components["schemas"]["Session"][];
        };
        /** UndoIn */
        UndoIn: {
            /** Decisions */
            decisions?: {
                [key: string]: "keep" | "restore";
            };
            /** Expected Revision */
            expected_revision: string;
            /** Version Id */
            version_id: string;
        };
        /** UpdateExperienceGoal */
        UpdateExperienceGoal: {
            /** Baseline Ids */
            baseline_ids: string[];
            /** Expected Revision */
            expected_revision: string;
            /** Expected Snapshot */
            expected_snapshot: string;
            /** Question */
            question: string;
        };
        /** UploadIn */
        UploadIn: {
            /** Data */
            data: string;
            /** Name */
            name: string;
            pixel_effect?: components["schemas"]["PixelEffectSheet"] | null;
            /** Request Id */
            request_id?: string | null;
        };
        /** ValidateIn */
        ValidateIn: {
            /** Attempt Id */
            attempt_id: string;
            /** Expected Revision */
            expected_revision: number;
            /** Request Id */
            request_id: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "references" | "candidates" | "materials" | "proportions" | "rigging" | "animation" | "avatar";
            /** Version Id */
            version_id: string;
        };
        /** ValidationBrief */
        ValidationBrief: {
            /** Change If */
            change_if: string;
            /**
             * Excluded
             * @default
             */
            excluded?: string;
            /** Features */
            features: string[];
            /** Keep If */
            keep_if: string;
            /** Max Tokens */
            max_tokens?: number | null;
            /** Question */
            question: string;
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, never>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
        /** VariantApplyIn */
        VariantApplyIn: {
            /** Expected Source Revision */
            expected_source_revision: string;
        };
        /** VariantApplyResult */
        VariantApplyResult: {
            /** Applied Files */
            applied_files: string[];
            /** New Revision */
            new_revision: string;
            /** Previous Revision */
            previous_revision: string;
        };
        /** VariantCompareIn */
        VariantCompareIn: {
            /** Expected Source Revision */
            expected_source_revision: string;
            goal: components["schemas"]["ExperienceGoal"];
            /** Variants */
            variants: components["schemas"]["VariantSpec"][];
        };
        /** VariantComparisonReport */
        VariantComparisonReport: {
            baseline: components["schemas"]["ExperienceSample"];
            /** Baseline Endings */
            baseline_endings: {
                [key: string]: number;
            } | null;
            goal: components["schemas"]["ExperienceGoal"];
            /** Id */
            id: string;
            /** Recommended Variant Id */
            recommended_variant_id: string | null;
            /** Source Revision */
            source_revision: string;
            /** Variants */
            variants: components["schemas"]["VariantResult"][];
        };
        /** VariantResult */
        VariantResult: {
            /** Candidate Revision */
            candidate_revision: string;
            /** Changed Files */
            changed_files: string[];
            /** Distance Delta */
            distance_delta: number | null;
            /** Endings */
            endings: {
                [key: string]: number;
            } | null;
            /** Files */
            files: {
                [key: string]: string;
            };
            /** Id */
            id: string;
            /** Label */
            label: string;
            sample: components["schemas"]["ExperienceSample"];
            /**
             * Summary
             * @default
             */
            summary?: string;
        };
        /** VariantSpec */
        VariantSpec: {
            /** Files */
            files: {
                [key: string]: string;
            };
            /** Id */
            id: string;
            /** Label */
            label: string;
            /**
             * Summary
             * @default
             */
            summary?: string;
        };
        /** VariantState */
        VariantState: {
            report: components["schemas"]["VariantComparisonReport"] | null;
            /** Source Revision */
            source_revision: string;
        };
        /** VerificationIn */
        VerificationIn: {
            acceptance: components["schemas"]["AcceptanceContract"];
            /** Expected Revision */
            expected_revision: string;
            /** Max Run Tokens */
            max_run_tokens?: number | null;
            /** Request Id */
            request_id: string;
            /** Source Run Id */
            source_run_id?: string | null;
        };
        /** VersionTrial */
        VersionTrial: {
            /** Baseline Id */
            baseline_id: string;
            /** Baseline Revision */
            baseline_revision: number;
            /** Expected Revision */
            expected_revision: string;
            /** Version Id */
            version_id: string;
        };
        /** Viewport */
        Viewport: {
            /** X */
            x: number;
            /** Y */
            y: number;
            /** Zoom */
            zoom: number;
        };
        /** VisualDecision */
        VisualDecision: {
            /**
             * Action
             * @enum {string}
             */
            action: "accept_difference" | "request_change";
            /** Evidence Id */
            evidence_id: string;
            /** Issue Id */
            issue_id: string;
            /** Reason */
            reason: string;
        };
        /** VisualSetup */
        VisualSetup: {
            /**
             * Camera
             * @description 项目定义的固定镜头标识
             */
            camera: string;
            /**
             * Scene
             * @description 项目定义的场景标识
             */
            scene: string;
            /**
             * State
             * @description 项目定义的状态预设，如菜单或受伤反馈
             */
            state: string;
            /**
             * Time Ms
             * @description 项目模拟/动画时间点，毫秒
             */
            time_ms: number;
        };
        /** VisualTarget */
        VisualTarget: {
            /** Allowed Differences */
            allowed_differences?: string[];
            /** Criterion Id */
            criterion_id: string;
            /**
             * Frame Labels
             * @description 须评审的截图标签；留空覆盖所选画面
             */
            frame_labels?: string[];
            /** Must Match */
            must_match: string[];
            /**
             * Purpose
             * @description 参考用途：布局、配色、造型、材质或氛围
             */
            purpose: string;
            /**
             * Reference Asset Id
             * @default
             */
            reference_asset_id?: string;
            /**
             * Reference Path
             * @default
             */
            reference_path?: string;
            /**
             * Reference Sha256
             * @description 运行时记录的参考图哈希，首次规划留空
             * @default
             */
            reference_sha256?: string;
        };
        /** Wallet */
        Wallet: {
            /** Available */
            available: number;
            /** Cached Points Per 1K */
            cached_points_per_1k: number;
            /** Entries */
            entries: components["schemas"]["PointEntry"][];
            /** Input Points Per 1K */
            input_points_per_1k: number;
            /**
             * Label
             * @default
             */
            label?: string;
            /** Max Output Tokens */
            max_output_tokens: number;
            /**
             * Media Enabled
             * @default false
             */
            media_enabled?: boolean;
            /** Model */
            model: string;
            /** Offers */
            offers?: components["schemas"]["ModelOffer"][];
            /** Output Points Per 1K */
            output_points_per_1k: number;
            /** Packages */
            packages?: components["schemas"]["PointPackage"][];
            /** Payment Mode */
            payment_mode?: ("sandbox" | "production") | null;
            /** Recharges */
            recharges?: components["schemas"]["RechargeOrder"][];
            /** Reserved */
            reserved: number;
            /** Run Limit Points */
            run_limit_points: number;
            /** Runs */
            runs: components["schemas"]["RunCharge"][];
            /** Username */
            username: string;
            /**
             * Vision
             * @default true
             */
            vision?: boolean;
        };
        /** WebCoverage */
        WebCoverage: {
            /** Areas */
            areas?: ("start" | "controls" | "progress" | "ending" | "restart" | "layout" | "feedback")[];
            /** Devices */
            devices?: ("desktop" | "mobile")[];
        };
        /** WechatPreview */
        WechatPreview: {
            /** Preview Id */
            preview_id: string;
            /** Qr Url */
            qr_url: string;
            review: components["schemas"]["RecordedDeviceReview"] | null;
            /** Revision */
            revision: string;
        };
        /** WorkspaceSkillInput */
        WorkspaceSkillInput: {
            /**
             * Activation
             * @default on_demand
             * @enum {string}
             */
            activation?: "always" | "on_demand";
            /** Capabilities */
            capabilities?: components["schemas"]["SkillCapability"][];
            /** Description */
            description: string;
            /**
             * Enabled
             * @default true
             */
            enabled?: boolean;
            /** Engines */
            engines?: string[];
            /** Expected Version */
            expected_version?: number | null;
            /** Instructions */
            instructions: string;
            /** Name */
            name: string;
            /** Parameters */
            parameters?: components["schemas"]["SkillParameter"][];
            /** Roles */
            roles?: string[];
            /** Source Run Id */
            source_run_id?: string | null;
        };
        /** WorkspaceUpdate */
        WorkspaceUpdate: {
            /** Auto Dream */
            auto_dream?: boolean | null;
            /** Expected Version */
            expected_version: number;
            /**
             * Shared Knowledge
             * @default false
             */
            shared_knowledge?: boolean;
            /**
             * Shared Mcps
             * @default false
             */
            shared_mcps?: boolean;
            /**
             * Shared Memory
             * @default false
             */
            shared_memory?: boolean;
            /**
             * Shared Skills
             * @default false
             */
            shared_skills?: boolean;
            /** Skill Presets */
            skill_presets?: string[] | null;
        };
        /** WorldActionStats */
        WorldActionStats: {
            /**
             * Attempt Count
             * @default 0
             */
            attempt_count?: number;
            /**
             * No Op Count
             * @default 0
             */
            no_op_count?: number;
            /** Numeric Deltas */
            numeric_deltas?: {
                [key: string]: {
                    [key: string]: number;
                };
            };
            /** Outcome Counts */
            outcome_counts?: {
                [key: string]: number;
            };
            /** Samples */
            samples?: components["schemas"]["WorldAttempt"][];
        };
        /** WorldAttempt */
        WorldAttempt: {
            /** Context */
            context: {
                [key: string]: string | boolean | number;
            };
            /** Duration Ms */
            duration_ms: number;
            /**
             * Outcome Type
             * @enum {string}
             */
            outcome_type: "win" | "loss" | "changed" | "boundary" | "no_op" | "unknown";
            /** Route */
            route: string;
            /** Step */
            step: number;
        };
        /** WorldBindings */
        WorldBindings: {
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Comparable Count */
            comparable_count: number;
            contrast?: components["schemas"]["WorldContrast"] | null;
            /** Experiments */
            experiments?: components["schemas"]["WorldExperimentPlan"][];
            /** Node Id */
            node_id: string;
            /** Revision */
            revision: string;
            /** Sites */
            sites: components["schemas"]["WorldCodeSite"][];
            /** Transitions */
            transitions: components["schemas"]["WorldTransition"][];
            /** Unknown Count */
            unknown_count: number;
            /** Warnings */
            warnings: string[];
        };
        /** WorldBindingsRequest */
        WorldBindingsRequest: {
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
            /** Node Id */
            node_id: string;
        };
        /** WorldCodeSite */
        WorldCodeSite: {
            /** Column */
            column: number;
            /** Event */
            event: string | null;
            /** Fields */
            fields: string[];
            /**
             * Kind
             * @enum {string}
             */
            kind: "expose" | "write" | "config" | "read" | "key" | "listener" | "selector";
            /** Line */
            line: number;
            /** Path */
            path: string;
            /** Rules */
            rules: string[];
            /** Symbol */
            symbol: string | null;
        };
        /** WorldConditionCounts */
        WorldConditionCounts: {
            /** False Count */
            false_count: number;
            /** True Count */
            true_count: number;
        };
        /** WorldContrast */
        WorldContrast: {
            /** Field */
            field: string;
            /** First */
            first: number;
            /** Second */
            second: number;
            /** Seed */
            seed: number;
        };
        /** WorldDecision */
        WorldDecision: {
            /** Alternate */
            alternate: string;
            /** First Difference */
            first_difference: number | null;
            /** Fork Step */
            fork_step: number;
            /** Original */
            original: string;
            /** Outcomes */
            outcomes: components["schemas"]["WorldDifference"][];
        };
        /** WorldDifference */
        WorldDifference: {
            /** Alternate */
            alternate: string | boolean | number;
            /** Original */
            original: string | boolean | number;
            /** Path */
            path: string;
        };
        /** WorldExperimentPlan */
        WorldExperimentPlan: {
            /** Action */
            action: string;
            /** Before */
            before: string | boolean | number;
            /** Column */
            column: number;
            /** Condition */
            condition: string;
            /** Control Value */
            control_value: number;
            /** Device */
            device: string;
            /** Duration Ms */
            duration_ms: number;
            /** Field */
            field: string;
            /** Id */
            id: string;
            /** Limit Field */
            limit_field?: string | null;
            /** Limit Value */
            limit_value?: number | null;
            /** Line */
            line: number;
            /** Original */
            original: string | boolean | number;
            /** Path */
            path: string;
            result?: components["schemas"]["WorldExperimentResult"] | null;
            /** Route */
            route: string;
            rule?: components["schemas"]["WorldRuleGuard"] | null;
            /** Seed */
            seed: number;
            /** Step */
            step: number;
            /** Target */
            target: string;
            /** Test Value */
            test_value: number;
        };
        /** WorldExperimentRequest */
        WorldExperimentRequest: {
            /**
             * Compare Idle
             * @default false
             */
            compare_idle?: boolean;
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
            /** Node Id */
            node_id: string;
            /** Plan Id */
            plan_id: string;
        };
        /** WorldExperimentResult */
        WorldExperimentResult: {
            /** Control */
            control: components["schemas"]["WorldTrial"][];
            /** Created At */
            created_at: string;
            idle?: components["schemas"]["WorldIdleComparison"] | null;
            /** Plan Id */
            plan_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "changed" | "same" | "not_reached" | "not_crossed" | "unstable";
            /** Variant */
            variant: components["schemas"]["WorldTrial"][];
        };
        /**
         * WorldIdleComparison
         * @description Repeat both values without the last input. A wait is never an acceptance run.
         */
        WorldIdleComparison: {
            /** Before */
            before: string | boolean | number;
            /** Control */
            control: components["schemas"]["WorldTrial"][];
            /**
             * Status
             * @enum {string}
             */
            status: "supported" | "counterexample" | "also_idle" | "unstable" | "inconclusive";
            /** Variant */
            variant: components["schemas"]["WorldTrial"][];
        };
        /** WorldLink */
        WorldLink: {
            /** Count */
            count: number;
            /**
             * Kind
             * @enum {string}
             */
            kind: "design" | "binding" | "observed" | "requirement";
            /** Label */
            label: string;
            /** Samples */
            samples: components["schemas"]["WorldSample"][];
            /** Source */
            source: string;
            /** Target */
            target: string;
        };
        /** WorldModel */
        WorldModel: {
            /** Action Stats */
            action_stats: {
                [key: string]: components["schemas"]["WorldActionStats"];
            };
            /** Canvas Revision */
            canvas_revision: string | null;
            decision: components["schemas"]["WorldDecision"] | null;
            lab?: components["schemas"]["LabResult"] | null;
            /** Links */
            links: components["schemas"]["WorldLink"][];
            native?: components["schemas"]["GodotObservation"] | null;
            /**
             * Native Available
             * @default false
             */
            native_available?: boolean;
            /** Nodes */
            nodes: components["schemas"]["WorldNode"][];
            /** Revision */
            revision: string;
            /** Routes */
            routes: components["schemas"]["WorldRoute"][];
            /** Rule Differences */
            rule_differences?: components["schemas"]["WorldRuleDifference"][];
            /** Warnings */
            warnings: string[];
        };
        /** WorldNode */
        WorldNode: {
            /** Canvas Id */
            canvas_id: string | null;
            /** Detail */
            detail: string;
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "entity" | "level" | "rule" | "parameter" | "input" | "state" | "baseline";
            /** Name */
            name: string;
        };
        /** WorldObservation */
        WorldObservation: {
            /** Collections */
            collections: {
                [key: string]: components["schemas"]["CollectionSummary"];
            };
            /** Dropped Paths */
            dropped_paths: string[];
            /** Error */
            error: string | null;
            /** Step */
            step: number;
            /** Truncated */
            truncated: boolean;
        };
        /** WorldRoute */
        WorldRoute: {
            /** Device */
            device: string;
            /** Id */
            id: string;
            /** Name */
            name: string;
            /** Observations */
            observations?: components["schemas"]["WorldObservation"][];
            /** Report Url */
            report_url: string;
            /** Seed */
            seed: number | null;
            /**
             * Source
             * @enum {string}
             */
            source: "preview" | "recorded" | "regression" | "delivery" | "task" | "exploration" | "diagnostic";
        };
        /** WorldRuleDifference */
        WorldRuleDifference: {
            /** Actual */
            actual: number | boolean;
            /** Before */
            before: number | boolean;
            /** Expected */
            expected: number | boolean;
            /** Field */
            field: string;
            /** Route */
            route: string;
            /** Rule */
            rule: string;
            /** Step */
            step: number;
        };
        /** WorldRuleGuard */
        WorldRuleGuard: {
            /** Action */
            action: string;
            /** Column */
            column: number;
            /** Line */
            line: number;
            /**
             * Path
             * @constant
             */
            path: "src/rules.js";
        };
        /** WorldRules */
        WorldRules: {
            /** Canvas Revision */
            canvas_revision: string | null;
            /** Revision */
            revision: string;
            /** Sources */
            sources: components["schemas"]["RuleSource"][];
            /** Warnings */
            warnings: string[];
        };
        /** WorldRulesRequest */
        WorldRulesRequest: {
            /** Expected Canvas Revision */
            expected_canvas_revision: string | null;
            /** Expected Revision */
            expected_revision: string;
        };
        /** WorldSample */
        WorldSample: {
            /** After */
            after: string | boolean | number;
            /** Before */
            before: string | boolean | number;
            /** Context */
            context: {
                [key: string]: string | boolean | number;
            };
            /** Duration Ms */
            duration_ms: number;
            /**
             * Outcome Type
             * @enum {string}
             */
            outcome_type: "win" | "loss" | "changed" | "boundary" | "no_op" | "unknown";
            /** Route */
            route: string;
            /** Step */
            step: number;
        };
        /** WorldSourceRequest */
        WorldSourceRequest: {
            /** Expected Revision */
            expected_revision: string;
            /** Field */
            field: string;
            /** Route Id */
            route_id: string;
            /** Step */
            step: number;
        };
        /** WorldSourceResult */
        WorldSourceResult: {
            /** Action */
            action: string;
            /** After */
            after: string | boolean | number;
            /** After Frame */
            after_frame: string | null;
            /** Before */
            before: string | boolean | number;
            /** Before Frame */
            before_frame: string | null;
            /** Candidates */
            candidates: components["schemas"]["SourceFunction"][];
            /** Device */
            device: string;
            /**
             * Dsl
             * @default false
             */
            dsl?: boolean;
            /** Duration Ms */
            duration_ms: number;
            /** Field */
            field: string;
            /** Idle */
            idle: string | boolean | number;
            /** Matched */
            matched: number;
            /** Revision */
            revision: string;
            /** Route Id */
            route_id: string;
            /** Seed */
            seed: number;
            /** Shared */
            shared: number;
            /**
             * Status
             * @enum {string}
             */
            status: "matched" | "also_idle" | "no_match";
            /** Step */
            step: number;
        };
        /** WorldTransition */
        WorldTransition: {
            /** Action */
            action: string;
            /** Before */
            before: string | boolean | number;
            /** Context */
            context: {
                [key: string]: string | boolean | number;
            };
            /** Device */
            device: string;
            /** Duration Ms */
            duration_ms: number;
            /** Missing */
            missing: string[];
            /** Outcomes */
            outcomes: components["schemas"]["TransitionResult"][];
        };
        /** WorldTrial */
        WorldTrial: {
            /** After */
            after: string | boolean | number;
            /** False Count */
            false_count: number;
            rule?: components["schemas"]["WorldConditionCounts"] | null;
            /** State Sha */
            state_sha: string;
            /** True Count */
            true_count: number;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
