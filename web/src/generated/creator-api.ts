// Generated from FastAPI. Run npm run contracts:generate to update.
export interface paths {
    "/api/access/pair": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pair */
        post: operations["pair_api_access_pair_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/access/url": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resource Url */
        post: operations["resource_url_api_access_url_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/capabilities/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Capability Status */
        get: operations["capability_status_api_capabilities_status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Posts */
        get: operations["list_posts_api_community_posts_get"];
        put?: never;
        /** Publish */
        post: operations["publish_api_community_posts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts/{post_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Post */
        get: operations["get_post_api_community_posts__post_id__get"];
        put?: never;
        post?: never;
        /** Unpublish */
        delete: operations["unpublish_api_community_posts__post_id__delete"];
        options?: never;
        head?: never;
        /** Update Post */
        patch: operations["update_post_api_community_posts__post_id__patch"];
        trace?: never;
    };
    "/api/community/posts/{post_id}/comments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Comments */
        get: operations["list_comments_api_community_posts__post_id__comments_get"];
        put?: never;
        /** Add Comment */
        post: operations["add_comment_api_community_posts__post_id__comments_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts/{post_id}/like": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Like
         * @description Single local creator, so a like is a toggle rather than an ever-growing counter.
         */
        post: operations["like_api_community_posts__post_id__like_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts/{post_id}/releases": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Publish Release */
        post: operations["publish_release_api_community_posts__post_id__releases_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts/{post_id}/releases/{release_id}/confirm-public-play": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirm Public Play */
        post: operations["confirm_public_play_api_community_posts__post_id__releases__release_id__confirm_public_play_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/community/posts/{post_id}/releases/{release_id}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Download Player Release */
        get: operations["download_player_release_api_community_posts__post_id__releases__release_id__download_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/context/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Context */
        post: operations["preview_context_api_context_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/catalog": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Catalog */
        get: operations["catalog_api_development_catalog_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Drafts */
        get: operations["drafts_api_development_drafts_get"];
        put?: never;
        /** Create */
        post: operations["create_api_development_drafts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get */
        get: operations["get_api_development_drafts__identity__get"];
        /** Save */
        put: operations["save_api_development_drafts__identity__put"];
        post?: never;
        /** Delete */
        delete: operations["delete_api_development_drafts__identity__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel */
        post: operations["cancel_api_development_drafts__identity__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}/generate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generate */
        post: operations["generate_api_development_drafts__identity__generate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}/install": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Install */
        post: operations["install_api_development_drafts__identity__install_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore */
        post: operations["restore_api_development_drafts__identity__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/drafts/{identity}/trials": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Trial */
        post: operations["trial_api_development_drafts__identity__trials_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/from-project": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** From Project */
        post: operations["from_project_api_development_from_project_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/development/projects/{project_id}/source": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Project Source */
        get: operations["project_source_api_development_projects__project_id__source_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/effects/recommend": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Recommend Effects */
        post: operations["recommend_effects_api_effects_recommend_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/effects/remix": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Remix Effect */
        post: operations["remix_effect_api_effects_remix_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/engines": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Engines */
        get: operations["engines_api_engines_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/engines/paths": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Engine Paths */
        get: operations["engine_paths_api_engines_paths_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/engines/toolchains": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Toolchain Environments */
        get: operations["toolchain_environments_api_engines_toolchains_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/examples": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Examples */
        get: operations["list_examples_api_examples_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/examples/{example_id}/cover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Example Cover */
        get: operations["example_cover_api_examples__example_id__cover_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/examples/{example_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Example */
        get: operations["preview_example_api_examples__example_id__preview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/examples/{example_id}/remix": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Remix Example */
        post: operations["remix_example_api_examples__example_id__remix_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/blender-rt": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Blender Rt State */
        get: operations["blender_rt_state_api_extensions_blender_rt_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Toggle Blender Rt */
        patch: operations["toggle_blender_rt_api_extensions_blender_rt_patch"];
        trace?: never;
    };
    "/api/extensions/blender-rt/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start Blender Rt
         * @description Explicit creator action; launching a GUI does not grant AI execution access.
         */
        post: operations["start_blender_rt_api_extensions_blender_rt_start_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/blender-rt/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Test Blender Rt
         * @description 允许在启用前检测：只读 /doctor，不会在 Blender 中执行代码。
         */
        post: operations["test_blender_rt_api_extensions_blender_rt_test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/mcp": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Mcps */
        get: operations["mcps_api_extensions_mcp_get"];
        put?: never;
        /** Create Mcp */
        post: operations["create_mcp_api_extensions_mcp_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/mcp/{item_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Mcp */
        put: operations["update_mcp_api_extensions_mcp__item_id__put"];
        post?: never;
        /** Delete Mcp */
        delete: operations["delete_mcp_api_extensions_mcp__item_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/mcp/{item_id}/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Test Mcp */
        post: operations["test_mcp_api_extensions_mcp__item_id__test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/plugins": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Plugins */
        get: operations["plugins_api_extensions_plugins_get"];
        put?: never;
        /** Install Plugin */
        post: operations["install_plugin_api_extensions_plugins_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/plugins/{item_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Plugin */
        delete: operations["delete_plugin_api_extensions_plugins__item_id__delete"];
        options?: never;
        head?: never;
        /** Toggle Plugin */
        patch: operations["toggle_plugin_api_extensions_plugins__item_id__patch"];
        trace?: never;
    };
    "/api/extensions/plugins/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Plugin */
        post: operations["preview_plugin_api_extensions_plugins_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/extensions/project-types": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Project Types */
        get: operations["project_types_api_extensions_project_types_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/game-components": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Game Component Catalog */
        get: operations["game_component_catalog_api_game_components_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/game-components/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Validate Game Component */
        post: operations["validate_game_component_api_game_components_validate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Health */
        get: operations["health_api_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Knowledge */
        get: operations["knowledge_api_knowledge_get"];
        put?: never;
        /** Create Knowledge */
        post: operations["create_knowledge_api_knowledge_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge-sources": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Knowledge Sources */
        get: operations["knowledge_sources_api_knowledge_sources_get"];
        put?: never;
        /** Create Knowledge Source */
        post: operations["create_knowledge_source_api_knowledge_sources_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge-sources/{source_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Knowledge Source */
        delete: operations["delete_knowledge_source_api_knowledge_sources__source_id__delete"];
        options?: never;
        head?: never;
        /** Patch Knowledge Source */
        patch: operations["patch_knowledge_source_api_knowledge_sources__source_id__patch"];
        trace?: never;
    };
    "/api/knowledge-sources/{source_id}/resolve": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resolve Knowledge Source */
        post: operations["resolve_knowledge_source_api_knowledge_sources__source_id__resolve_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge-sources/{source_id}/stop": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Stop Knowledge Source */
        post: operations["stop_knowledge_source_api_knowledge_sources__source_id__stop_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge-sources/{source_id}/sync": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sync Knowledge Source */
        post: operations["sync_knowledge_source_api_knowledge_sources__source_id__sync_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge-space": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Knowledge Space */
        get: operations["knowledge_space_api_knowledge_space_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge/{item_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Knowledge */
        put: operations["update_knowledge_api_knowledge__item_id__put"];
        post?: never;
        /** Delete Knowledge */
        delete: operations["delete_knowledge_api_knowledge__item_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge/{item_id}/check-citations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Check Citations */
        post: operations["check_citations_api_knowledge__item_id__check_citations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge/{item_id}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore Knowledge */
        post: operations["restore_knowledge_api_knowledge__item_id__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge/game-wiki/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Search Game Wiki */
        get: operations["search_game_wiki_api_knowledge_game_wiki_search_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/knowledge/godot-wiki/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Search Godot Wiki */
        get: operations["search_godot_wiki_api_knowledge_godot_wiki_search_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/onboarding": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Onboarding */
        get: operations["get_onboarding_api_onboarding_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/onboarding/complete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Complete Onboarding */
        post: operations["complete_onboarding_api_onboarding_complete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Projects */
        get: operations["list_projects_api_projects_get"];
        put?: never;
        /** Create Project */
        post: operations["create_project_api_projects_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Project */
        get: operations["get_project_api_projects__pid__get"];
        put?: never;
        post?: never;
        /** Delete Project */
        delete: operations["delete_project_api_projects__pid__delete"];
        options?: never;
        head?: never;
        /** Edit Project */
        patch: operations["edit_project_api_projects__pid__patch"];
        trace?: never;
    };
    "/api/projects/{pid}/artifact": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Download Artifact */
        get: operations["download_artifact_api_projects__pid__artifact_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/assets": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Assets */
        get: operations["assets_api_projects__pid__assets_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/avatar-animations/bakes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Endpoint */
        get: operations["list_endpoint_api_projects__pid__avatar_animations_bakes_get"];
        put?: never;
        /** Create Endpoint */
        post: operations["create_endpoint_api_projects__pid__avatar_animations_bakes_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/avatar-animations/bakes/{request_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Endpoint */
        get: operations["get_endpoint_api_projects__pid__avatar_animations_bakes__request_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/avatar-animations/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export Endpoint */
        post: operations["export_endpoint_api_projects__pid__avatar_animations_export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/build": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Build */
        post: operations["build_api_projects__pid__build_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Canvas */
        get: operations["get_canvas_api_projects__pid__canvas_get"];
        /** Save Canvas */
        put: operations["save_canvas_api_projects__pid__canvas_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Workflow */
        get: operations["get_workflow_api_projects__pid__canvas__nid__character_workflow_get"];
        put?: never;
        /** Create Workflow */
        post: operations["create_workflow_api_projects__pid__canvas__nid__character_workflow_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/approve": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Approve Stage */
        post: operations["approve_stage_api_projects__pid__canvas__nid__character_workflow_approve_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/assemble": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Assemble Character */
        post: operations["assemble_character_api_projects__pid__canvas__nid__character_workflow_assemble_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/avatar-settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Save Avatar Settings */
        post: operations["save_avatar_settings_api_projects__pid__canvas__nid__character_workflow_avatar_settings_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/blender-frame": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Blender Frame
         * @description Explicit viewport observation; no arbitrary code or scene writes.
         */
        post: operations["blender_frame_api_projects__pid__canvas__nid__character_workflow_blender_frame_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/edit-copy": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Prepare Edit Copy */
        post: operations["prepare_edit_copy_api_projects__pid__canvas__nid__character_workflow_edit_copy_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export Character */
        post: operations["export_character_api_projects__pid__canvas__nid__character_workflow_export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/external": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Submit External */
        post: operations["submit_external_api_projects__pid__canvas__nid__character_workflow_external_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/fork": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Fork Version */
        post: operations["fork_version_api_projects__pid__canvas__nid__character_workflow_fork_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/handoff": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Handoff */
        get: operations["get_handoff_api_projects__pid__canvas__nid__character_workflow_handoff_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/import-check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Check Import
         * @description 只读：实测一个已导入但尚未登记的模型，返回检查结果与可自动修复的问题。
         */
        get: operations["check_import_api_projects__pid__canvas__nid__character_workflow_import_check_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/parts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Save Parts */
        post: operations["save_parts_api_projects__pid__canvas__nid__character_workflow_parts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/parts-check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Check Parts */
        get: operations["check_parts_api_projects__pid__canvas__nid__character_workflow_parts_check_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/proportions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Adjust Proportions */
        post: operations["adjust_proportions_api_projects__pid__canvas__nid__character_workflow_proportions_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/render-sequence": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Submit Render Sequence */
        post: operations["submit_render_sequence_api_projects__pid__canvas__nid__character_workflow_render_sequence_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/repair": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Repair Import */
        post: operations["repair_import_api_projects__pid__canvas__nid__character_workflow_repair_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore Version */
        post: operations["restore_version_api_projects__pid__canvas__nid__character_workflow_restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start Stage */
        post: operations["start_stage_api_projects__pid__canvas__nid__character_workflow_start_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/{nid}/character-workflow/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Validate Character */
        post: operations["validate_character_api_projects__pid__canvas__nid__character_workflow_validate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/apply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Apply Values */
        post: operations["apply_values_api_projects__pid__canvas_apply_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/assist": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Assist */
        post: operations["assist_api_projects__pid__canvas_assist_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/balance": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Latest Balance */
        get: operations["latest_balance_api_projects__pid__canvas_balance_get"];
        put?: never;
        /** Run Balance */
        post: operations["run_balance_api_projects__pid__canvas_balance_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/binding": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Validate Binding */
        post: operations["validate_binding_api_projects__pid__canvas_binding_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/bindings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Check Bindings */
        post: operations["check_bindings_api_projects__pid__canvas_bindings_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/blockout/fit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Fit Replacement
         * @description Blender imports the library asset, fits it uniformly into the slot box and exports a placed GLB.
         */
        post: operations["fit_replacement_api_projects__pid__canvas_blockout_fit_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/blockout/plan": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Plan Blockout
         * @description LLM plans the boxes; Blender builds them and reports measured bounding boxes.
         */
        post: operations["plan_blockout_api_projects__pid__canvas_blockout_plan_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/compile": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Compile Canvas
         * @description 干跑：把画布节点编译成现有专家任务图，不调用模型、不启动运行。
         */
        post: operations["compile_canvas_api_projects__pid__canvas_compile_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/contract": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Contract State */
        get: operations["contract_state_api_projects__pid__canvas_contract_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/contract/compile": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Compile Game Contract */
        post: operations["compile_game_contract_api_projects__pid__canvas_contract_compile_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/design-package": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Design Package */
        post: operations["design_package_api_projects__pid__canvas_design_package_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/drift": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Drift State */
        get: operations["drift_state_api_projects__pid__canvas_drift_get"];
        put?: never;
        /** Run Drift */
        post: operations["run_drift_api_projects__pid__canvas_drift_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/effects/compose": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Compose Effect
         * @description AI returns a validated editable draft. Adoption and canvas saving stay explicit.
         */
        post: operations["compose_effect_api_projects__pid__canvas_effects_compose_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/entity-map": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Entity Map */
        get: operations["get_entity_map_api_projects__pid__canvas_entity_map_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/experience": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Experience State */
        get: operations["experience_state_api_projects__pid__canvas_experience_get"];
        /** Save Experience Goal */
        put: operations["save_experience_goal_api_projects__pid__canvas_experience_put"];
        /** Measure Experience */
        post: operations["measure_experience_api_projects__pid__canvas_experience_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/experience/{report_id}/apply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Apply Experience */
        post: operations["apply_experience_api_projects__pid__canvas_experience__report_id__apply_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/extract": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Extract */
        post: operations["extract_api_projects__pid__canvas_extract_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/generations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Generations */
        get: operations["list_generations_api_projects__pid__canvas_generations_get"];
        put?: never;
        /** Start Generation */
        post: operations["start_generation_api_projects__pid__canvas_generations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/generations/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Generation */
        get: operations["get_generation_api_projects__pid__canvas_generations__job_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/generations/{job_id}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resume Generation */
        post: operations["resume_generation_api_projects__pid__canvas_generations__job_id__resume_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/generations/state": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Generation State */
        get: operations["generation_state_api_projects__pid__canvas_generations_state_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/office-preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Office Preview */
        post: operations["office_preview_api_projects__pid__canvas_office_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/production": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Production Canvas */
        post: operations["production_canvas_api_projects__pid__canvas_production_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run Canvas
         * @description 把编译出的任务图交给现有专家团运行时执行；节点级重跑也走这里。
         */
        post: operations["run_canvas_api_projects__pid__canvas_run_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/telemetry/{post_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Canvas Telemetry */
        get: operations["get_canvas_telemetry_api_projects__pid__canvas_telemetry__post_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Validate Document */
        post: operations["validate_document_api_projects__pid__canvas_validate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/variants": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Variant State */
        get: operations["variant_state_api_projects__pid__canvas_variants_get"];
        put?: never;
        /** Run Variants */
        post: operations["run_variants_api_projects__pid__canvas_variants_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/variants/{report_id}/apply/{variant_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Apply Canvas Variant */
        post: operations["apply_canvas_variant_api_projects__pid__canvas_variants__report_id__apply__variant_id__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/workflows": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Workflows */
        get: operations["list_workflows_api_projects__pid__canvas_workflows_get"];
        put?: never;
        /** Start Workflow */
        post: operations["start_workflow_api_projects__pid__canvas_workflows_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/workflows/{workflow_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Workflow */
        post: operations["cancel_workflow_api_projects__pid__canvas_workflows__workflow_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/workflows/{workflow_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retry Workflow */
        post: operations["retry_workflow_api_projects__pid__canvas_workflows__workflow_id__retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/canvas/workflows/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Workflow */
        post: operations["preview_workflow_api_projects__pid__canvas_workflows_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/commerce": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Commerce */
        get: operations["get_commerce_api_projects__pid__commerce_get"];
        /** Save Commerce */
        put: operations["save_commerce_api_projects__pid__commerce_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/commerce/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Export Storefront */
        get: operations["export_storefront_api_projects__pid__commerce_download_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/components": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Project Game Components */
        get: operations["project_game_components_api_projects__pid__components_get"];
        put?: never;
        /** Install Game Component */
        post: operations["install_game_component_api_projects__pid__components_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/components/{component_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Remove Game Component */
        delete: operations["remove_game_component_api_projects__pid__components__component_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/components/{component_id}/manifest": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Project Game Component Manifest */
        get: operations["project_game_component_manifest_api_projects__pid__components__component_id__manifest_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/components/{component_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Component */
        post: operations["preview_component_api_projects__pid__components__component_id__preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/console": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Console */
        post: operations["console_api_projects__pid__console_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/conversations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Chats */
        get: operations["list_chats_api_projects__pid__conversations_get"];
        put?: never;
        /** Create Chat */
        post: operations["create_chat_api_projects__pid__conversations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/conversations/{cid}/activate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Activate Chat */
        post: operations["activate_chat_api_projects__pid__conversations__cid__activate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/conversations/{cid}/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Search Chat */
        get: operations["search_chat_api_projects__pid__conversations__cid__search_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/delivery": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Delivery */
        get: operations["delivery_api_projects__pid__delivery_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/doctor": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Doctor */
        get: operations["doctor_api_projects__pid__doctor_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Download Project */
        get: operations["download_project_api_projects__pid__download_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/example-tuning": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Tuning */
        get: operations["get_tuning_api_projects__pid__example_tuning_get"];
        /** Save Tuning */
        put: operations["save_tuning_api_projects__pid__example_tuning_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/example-tuning/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Tuning */
        post: operations["preview_tuning_api_projects__pid__example_tuning_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/example-tuning/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Tuning */
        post: operations["undo_tuning_api_projects__pid__example_tuning_undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** File */
        get: operations["file_api_projects__pid__file_get"];
        /** Save File */
        put: operations["save_file_api_projects__pid__file_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Files */
        get: operations["files_api_projects__pid__files_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/game-tuning": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Game Tuning */
        get: operations["get_game_tuning_api_projects__pid__game_tuning_get"];
        /** Save Game Tuning */
        put: operations["save_game_tuning_api_projects__pid__game_tuning_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/game-tuning/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Game Tuning */
        post: operations["undo_game_tuning_api_projects__pid__game_tuning_undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/images": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Image */
        post: operations["create_image_api_projects__pid__images_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/imports/local-model": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Import Local Model
         * @description Authenticated local-file handoff, copied into project storage; never exposes a file URL.
         */
        post: operations["import_local_model_api_projects__pid__imports_local_model_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/iterations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Feedback */
        get: operations["list_feedback_api_projects__pid__iterations_get"];
        put?: never;
        /** Add Feedback */
        post: operations["add_feedback_api_projects__pid__iterations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/iterations/{identity}/draft": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Next Iteration */
        get: operations["next_iteration_api_projects__pid__iterations__identity__draft_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/memories": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Memories */
        get: operations["memories_api_projects__pid__memories_get"];
        put?: never;
        /** Add Memory */
        post: operations["add_memory_api_projects__pid__memories_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/memories/{mid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Edit Memory */
        patch: operations["edit_memory_api_projects__pid__memories__mid__patch"];
        trace?: never;
    };
    "/api/projects/{pid}/memories/dream": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Dream */
        post: operations["dream_api_projects__pid__memories_dream_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/memories/dreams": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Dreams */
        get: operations["dreams_api_projects__pid__memories_dreams_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/memories/dreams/{did}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Dream */
        post: operations["undo_dream_api_projects__pid__memories_dreams__did__undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/messages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Im Message */
        post: operations["im_message_api_projects__pid__messages_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Model */
        post: operations["create_model_api_projects__pid__models_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/native-play": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Native Play Status */
        get: operations["native_play_status_api_projects__pid__native_play_get"];
        put?: never;
        /** Launch Native Play */
        post: operations["launch_native_play_api_projects__pid__native_play_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/pages/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Export Page
         * @description Write the generated layout into the game. Files changed since the last export are reported, not overwritten.
         */
        post: operations["export_page_api_projects__pid__pages_export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/pages/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Page */
        post: operations["preview_page_api_projects__pid__pages_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtest-baselines": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Playtest Baselines */
        get: operations["playtest_baselines_api_projects__pid__playtest_baselines_get"];
        put?: never;
        /** Pin Baseline */
        post: operations["pin_baseline_api_projects__pid__playtest_baselines_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtest-baselines/{baseline_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Replace Baseline */
        put: operations["replace_baseline_api_projects__pid__playtest_baselines__baseline_id__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtest-baselines/record": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Record Baseline */
        post: operations["record_baseline_api_projects__pid__playtest_baselines_record_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtest-regression": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Playtest Regression */
        get: operations["get_playtest_regression_api_projects__pid__playtest_regression_get"];
        put?: never;
        /** Run Playtest Regression */
        post: operations["run_playtest_regression_api_projects__pid__playtest_regression_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Playtest */
        post: operations["playtest_api_projects__pid__playtests_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/playtests/{evidence_id}/frames/{frame}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Playtest Frame */
        get: operations["playtest_frame_api_projects__pid__playtests__evidence_id__frames__frame__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Url */
        get: operations["preview_url_api_projects__pid__preview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/promo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Promo Info */
        get: operations["promo_info_api_projects__pid__promo_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/promo/captures": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Capture */
        post: operations["capture_api_projects__pid__promo_captures_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/promo/poster": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Poster */
        post: operations["poster_api_projects__pid__promo_poster_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/publication": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Publication Info */
        get: operations["publication_info_api_projects__pid__publication_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/publication/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export Publication */
        post: operations["export_publication_api_projects__pid__publication_download_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/reports": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Reports */
        get: operations["reports_api_projects__pid__reports_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/reports/{name}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Report */
        get: operations["report_api_projects__pid__reports__name__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/rule-checks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Rule Checks */
        post: operations["rule_checks_api_projects__pid__rule_checks_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Runs */
        get: operations["list_runs_api_projects__pid__runs_get"];
        put?: never;
        /** Start Run */
        post: operations["start_run_api_projects__pid__runs_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/runs/active": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Active Runs */
        get: operations["active_runs_api_projects__pid__runs_active_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/runs/page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Runs Page */
        get: operations["runs_page_api_projects__pid__runs_page_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/schedules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Schedules */
        get: operations["schedules_api_projects__pid__schedules_get"];
        put?: never;
        /** Create Schedule */
        post: operations["create_schedule_api_projects__pid__schedules_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/schedules/{identity}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Schedule */
        delete: operations["delete_schedule_api_projects__pid__schedules__identity__delete"];
        options?: never;
        head?: never;
        /** Patch Schedule */
        patch: operations["patch_schedule_api_projects__pid__schedules__identity__patch"];
        trace?: never;
    };
    "/api/projects/{pid}/speech": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Speech */
        post: operations["create_speech_api_projects__pid__speech_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/template-sources": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Template Sources */
        get: operations["template_sources_api_projects__pid__template_sources_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/templates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Template */
        post: operations["create_template_api_projects__pid__templates_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/templates/draft": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Template Draft */
        post: operations["template_draft_api_projects__pid__templates_draft_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/transfer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Export Project */
        get: operations["export_project_api_projects__pid__transfer_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/undo-run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Undo */
        get: operations["preview_undo_api_projects__pid__undo_run_get"];
        put?: never;
        /** Undo Run */
        post: operations["undo_run_api_projects__pid__undo_run_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/uploads": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Asset
         * @description 用户附件存入项目资产库（来源 upload），专家可用 list_assets / import_asset 使用。
         */
        post: operations["upload_asset_api_projects__pid__uploads_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/usage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Usage */
        get: operations["usage_api_projects__pid__usage_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/verifications": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Verify */
        post: operations["verify_api_projects__pid__verifications_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Versions */
        get: operations["versions_api_projects__pid__versions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/versions/{vid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Version */
        get: operations["version_api_projects__pid__versions__vid__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/versions/{vid}/fork": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Fork Version */
        post: operations["fork_version_api_projects__pid__versions__vid__fork_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/versions/{vid}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore */
        post: operations["restore_api_projects__pid__versions__vid__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Workspace */
        get: operations["workspace_api_projects__pid__workspace_get"];
        /** Update Workspace */
        put: operations["update_workspace_api_projects__pid__workspace_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/failure-patterns": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Failure Patterns */
        get: operations["failure_patterns_api_projects__pid__workspace_failure_patterns_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/failure-patterns/{identity}/candidate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Failure Candidate */
        post: operations["failure_candidate_api_projects__pid__workspace_failure_patterns__identity__candidate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skill-candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Skill Candidates */
        get: operations["skill_candidates_api_projects__pid__workspace_skill_candidates_get"];
        put?: never;
        /** Create Candidate */
        post: operations["create_candidate_api_projects__pid__workspace_skill_candidates_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/evaluate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Evaluate Candidate */
        post: operations["evaluate_candidate_api_projects__pid__workspace_skill_candidates__cid__evaluate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/publish": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Publish Candidate */
        post: operations["publish_candidate_api_projects__pid__workspace_skill_candidates__cid__publish_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/report": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Candidate Report */
        get: operations["candidate_report_api_projects__pid__workspace_skill_candidates__cid__report_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skill-candidates/{cid}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resume Candidate */
        post: operations["resume_candidate_api_projects__pid__workspace_skill_candidates__cid__resume_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skills": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Skill */
        post: operations["add_skill_api_projects__pid__workspace_skills_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skills/{identity}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Edit Skill */
        put: operations["edit_skill_api_projects__pid__workspace_skills__identity__put"];
        post?: never;
        /** Delete Skill */
        delete: operations["delete_skill_api_projects__pid__workspace_skills__identity__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skills/{identity}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore Skill */
        post: operations["restore_skill_api_projects__pid__workspace_skills__identity__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skills/{identity}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Skill Versions */
        get: operations["skill_versions_api_projects__pid__workspace_skills__identity__versions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/{pid}/workspace/skills/distill": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Distill Skill */
        post: operations["distill_skill_api_projects__pid__workspace_skills_distill_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/open": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Open Project */
        post: operations["open_project_api_projects_open_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/projects/transfer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Import Project */
        post: operations["import_project_api_projects_transfer_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/providers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Providers */
        get: operations["providers_api_providers_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/publications/gallery/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export Gallery */
        post: operations["export_gallery_api_publications_gallery_download_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/roles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Roles */
        get: operations["roles_api_roles_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Run */
        get: operations["get_run_api_runs__rid__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Run */
        post: operations["cancel_run_api_runs__rid__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Run Events */
        get: operations["run_events_api_runs__rid__events_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/mcp-apps/{aid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Resource */
        get: operations["resource_api_runs__rid__mcp_apps__aid__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/mcp-apps/{aid}/requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Prepare */
        post: operations["prepare_api_runs__rid__mcp_apps__aid__requests_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/mcp-apps/{aid}/requests/{call_id}/decision": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decide */
        post: operations["decide_api_runs__rid__mcp_apps__aid__requests__call_id__decision_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/pause": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pause Run */
        post: operations["pause_run_api_runs__rid__pause_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/permissions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Run Permissions */
        get: operations["run_permissions_api_runs__rid__permissions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/plan": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decide Plan */
        post: operations["decide_plan_api_runs__rid__plan_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/replay": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Run Replay */
        get: operations["run_replay_api_runs__rid__replay_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/replay/page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Run Replay Page */
        get: operations["run_replay_page_api_runs__rid__replay_page_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Resume Run */
        post: operations["resume_run_api_runs__rid__resume_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/steering": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Steer Run */
        post: operations["steer_run_api_runs__rid__steering_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{rid}/steering/{sid}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Withdraw Steering */
        delete: operations["withdraw_steering_api_runs__rid__steering__sid__delete"];
        options?: never;
        head?: never;
        /** Update Steering */
        patch: operations["update_steering_api_runs__rid__steering__sid__patch"];
        trace?: never;
    };
    "/api/runs/{rid}/tasks/{tid}/changes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Task Changes */
        get: operations["task_changes_api_runs__rid__tasks__tid__changes_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runtime/capabilities": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Runtime Capabilities */
        get: operations["runtime_capabilities_api_runtime_capabilities_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runtime/overview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Runtime Overview */
        get: operations["runtime_overview_api_runtime_overview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runtime/run-index/rebuild": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Rebuild Run Index */
        post: operations["rebuild_run_index_api_runtime_run_index_rebuild_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Settings */
        get: operations["get_settings_api_settings_get"];
        /** Put Settings */
        put: operations["put_settings_api_settings_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings/defaults": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Default Settings */
        get: operations["default_settings_api_settings_defaults_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Export Settings */
        get: operations["export_settings_api_settings_export_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings/model/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Test Model */
        post: operations["test_model_api_settings_model_test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Models */
        get: operations["models_api_settings_models_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings/tts/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Speech */
        post: operations["preview_speech_api_settings_tts_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/assets": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Assets */
        get: operations["assets_api_skill_market_assets_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/assets/{asset_id}/versions/{version}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Detail */
        get: operations["detail_api_skill_market_assets__asset_id__versions__version__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/config": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Configuration */
        get: operations["configuration_api_skill_market_config_get"];
        /** Save Configuration */
        put: operations["save_configuration_api_skill_market_config_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/delete-version": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Delete Version */
        post: operations["delete_version_api_skill_market_delete_version_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Download */
        post: operations["download_api_skill_market_download_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/install": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Install */
        post: operations["install_api_skill_market_install_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start Login */
        post: operations["start_login_api_skill_market_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/login/{identity}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Login Status */
        get: operations["login_status_api_skill_market_login__identity__get"];
        put?: never;
        post?: never;
        /** Cancel Login */
        delete: operations["cancel_login_api_skill_market_login__identity__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview */
        post: operations["preview_api_skill_market_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/publish": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Publish */
        post: operations["publish_api_skill_market_publish_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Test Connection */
        post: operations["test_connection_api_skill_market_test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-market/updates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Updates */
        post: operations["updates_api_skill_market_updates_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skills": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Skills */
        get: operations["skills_api_skills_get"];
        put?: never;
        /** Create Skill */
        post: operations["create_skill_api_skills_post"];
        delete?: never;
        options?: never;
        head?: never;
        /** Toggle Pack Skills */
        patch: operations["toggle_pack_skills_api_skills_patch"];
        trace?: never;
    };
    "/api/skills/{item_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Skill */
        put: operations["update_skill_api_skills__item_id__put"];
        post?: never;
        /** Delete Skill */
        delete: operations["delete_skill_api_skills__item_id__delete"];
        options?: never;
        head?: never;
        /** Toggle Skill */
        patch: operations["toggle_skill_api_skills__item_id__patch"];
        trace?: never;
    };
    "/api/skills/{item_id}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restore Skill */
        post: operations["restore_skill_api_skills__item_id__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skills/{item_id}/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Skill Versions */
        get: operations["skill_versions_api_skills__item_id__versions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skills/skillhub-export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Export Skillhub */
        post: operations["export_skillhub_api_skills_skillhub_export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/storage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Storage */
        get: operations["get_storage_api_storage_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/storage/clean": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Clean Storage */
        post: operations["clean_storage_api_storage_clean_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/teams": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Teams */
        get: operations["teams_api_teams_get"];
        put?: never;
        /** Create Team */
        post: operations["create_team_api_teams_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/teams/{item_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Team */
        put: operations["update_team_api_teams__item_id__put"];
        post?: never;
        /** Delete Team */
        delete: operations["delete_team_api_teams__item_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/templates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Templates */
        get: operations["templates_api_templates_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/templates/{identity}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Template */
        get: operations["template_api_templates__identity__get"];
        put?: never;
        post?: never;
        /** Remove Template */
        delete: operations["remove_template_api_templates__identity__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/templates/{identity}/cover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Template Cover */
        get: operations["template_cover_api_templates__identity__cover_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/templates/{identity}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Template */
        get: operations["preview_template_api_templates__identity__preview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/templates/{identity}/remix": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Remix Template */
        post: operations["remix_template_api_templates__identity__remix_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Public Gallery */
        get: operations["public_gallery_community_play__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Share Current */
        get: operations["share_current_community_play__post_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Share Current */
        get: operations["share_current_community_play__post_id___get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/boards/{board}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leaderboard */
        get: operations["leaderboard_community_play__post_id__player_boards__board__get"];
        put?: never;
        /** Submit Score */
        post: operations["submit_score_community_play__post_id__player_boards__board__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Login */
        post: operations["login_community_play__post_id__player_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Current Player */
        get: operations["current_player_community_play__post_id__player_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/register": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Register */
        post: operations["register_community_play__post_id__player_register_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/room": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Current Room */
        get: operations["current_room_community_play__post_id__player_room_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/rooms": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Room */
        post: operations["create_room_community_play__post_id__player_rooms_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/rooms/{code}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Room */
        put: operations["update_room_community_play__post_id__player_rooms__code__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/rooms/{code}/join": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Join Room */
        post: operations["join_room_community_play__post_id__player_rooms__code__join_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/rooms/{code}/membership": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Leave Room */
        delete: operations["leave_room_community_play__post_id__player_rooms__code__membership_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/saves": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Saves */
        get: operations["list_saves_community_play__post_id__player_saves_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/saves/{slot}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Load Save */
        get: operations["load_save_community_play__post_id__player_saves__slot__get"];
        /** Store Save */
        put: operations["store_save_community_play__post_id__player_saves__slot__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Logout */
        delete: operations["logout_community_play__post_id__player_session_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/telemetry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Record Telemetry */
        post: operations["record_telemetry_community_play__post_id__player_telemetry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/player/telemetry/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Telemetry Summary */
        get: operations["get_telemetry_summary_community_play__post_id__player_telemetry_summary_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/releases/{release_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Share Release */
        get: operations["share_release_community_play__post_id__releases__release_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/releases/{release_id}/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Share Release */
        get: operations["share_release_community_play__post_id__releases__release_id___get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/{post_id}/releases/{release_id}/{asset}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Read Release Asset */
        get: operations["read_release_asset_community_play__post_id__releases__release_id___asset__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/sdk/host.js": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Player Host */
        get: operations["player_host_community_play_sdk_host_js_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/sdk/player.css": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Player Css */
        get: operations["player_css_community_play_sdk_player_css_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/community/play/sdk/player.js": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Player Sdk */
        get: operations["player_sdk_community_play_sdk_player_js_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/files/{pid}/{path}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Project File */
        get: operations["project_file_files__pid___path__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/play/{pid}/{path}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Play
         * @description Both embedded and standalone previews leave the creator origin before executing code.
         */
        get: operations["play_play__pid___path__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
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
            changes: (components["schemas"]["ruojing__canvas_api__ChangeIn"] | components["schemas"]["DslChangeIn"])[];
            /** Expected Revision */
            expected_revision?: string | null;
            /**
             * Label
             * @default 画布数值同步
             */
            label?: string;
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
            binding: components["schemas"]["Binding"] | components["schemas"]["DslBindingQuery"];
            /**
             * Kind
             * @enum {string}
             */
            kind: "number" | "boolean";
        };
        /** BindingResult */
        BindingResult: {
            /** Binding */
            binding: components["schemas"]["Binding"] | components["schemas"]["DslBinding"];
            /** Value */
            value: boolean | number;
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
        /** CanvasWriteResult */
        CanvasWriteResult: {
            /** Anchor */
            anchor?: string | null;
            binding?: components["schemas"]["DslBinding"] | null;
            /** Error */
            error?: string | null;
            /** Id */
            id: string;
            /** Ok */
            ok: boolean;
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
        /** CitationCheckIn */
        CitationCheckIn: {
            /** Expected Version */
            expected_version: number;
        };
        /** CommentIn */
        CommentIn: {
            /** Content */
            content: string;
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
            /** Id */
            id: string;
            /**
             * Method
             * @enum {string}
             */
            method: "engine_validate" | "engine_run" | "simulate" | "playtest" | "visual_review" | "source_review" | "human_review";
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
             * @description state 的点分隔字段，如 phase、player.x；text 忽略此字段
             * @default phase
             */
            path?: string;
            /**
             * Source
             * @default state
             * @enum {string}
             */
            source?: "state" | "text";
            /** Value */
            value?: string | number | boolean | null;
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
        /** ExpertMapping */
        ExpertMapping: {
            /** Engine */
            engine: string;
            /** Roles */
            roles: string[];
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
            /** Id */
            id: string;
            /**
             * Rotationy
             * @default 0
             */
            rotationY?: number;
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
        /** HeatmapCell */
        HeatmapCell: {
            /** Count */
            count: number;
            /** Grid X */
            grid_x: number;
            /** Grid Y */
            grid_y: number;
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
            /** State */
            state?: ("active" | "resolved" | "superseded") | null;
            /** Text */
            text?: string | null;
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
            type: "game" | "params" | "entity" | "level" | "rule" | "note" | "text" | "image" | "video" | "model3d" | "effect" | "blockout" | "component" | "page";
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
        };
        /** PlanIn */
        PlanIn: {
            /** Model Policy */
            model_policy?: ("fast" | "balanced" | "quality") | null;
            /** Prompt */
            prompt: string;
        };
        /** PlayScenario */
        PlayScenario: {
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
            /** Width */
            width?: number | null;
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
            type: "game" | "params" | "entity" | "level" | "rule" | "note" | "text" | "image" | "video" | "model3d" | "effect" | "blockout" | "component" | "page";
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
        /** RoutePoint */
        RoutePoint: {
            /** X */
            x: number;
            /** Y */
            y: number;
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
            /** Target Dimension */
            target_dimension?: ("2d" | "3d") | null;
            /** Target Engine */
            target_engine?: string | null;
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
        /** TuningRevision */
        TuningRevision: {
            /** Expected Revision */
            expected_revision: string;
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
        /** WebCoverage */
        WebCoverage: {
            /** Areas */
            areas?: ("start" | "controls" | "progress" | "ending" | "restart" | "layout" | "feedback")[];
            /** Devices */
            devices?: ("desktop" | "mobile")[];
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
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    pair_api_access_pair_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PairIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resource_url_api_access_url_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResourceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    capability_status_api_capabilities_status_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    list_posts_api_community_posts_get: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                project_id?: string | null;
                tag?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publish_api_community_posts_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PostIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_post_api_community_posts__post_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unpublish_api_community_posts__post_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_post_api_community_posts__post_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PostPatchIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_comments_api_community_posts__post_id__comments_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_comment_api_community_posts__post_id__comments_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CommentIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    like_api_community_posts__post_id__like_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publish_release_api_community_posts__post_id__releases_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReleaseIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    confirm_public_play_api_community_posts__post_id__releases__release_id__confirm_public_play_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                release_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PublicPlayIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_player_release_api_community_posts__post_id__releases__release_id__download_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                release_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_context_api_context_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ContextPreview"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    catalog_api_development_catalog_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    drafts_api_development_drafts_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_api_development_drafts_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_api_development_drafts__identity__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_api_development_drafts__identity__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftSave"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_api_development_drafts__identity__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_api_development_drafts__identity__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftVersion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    generate_api_development_drafts__identity__generate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftGenerate"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    install_api_development_drafts__identity__install_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftVersion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_api_development_drafts__identity__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftRestore"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    trial_api_development_drafts__identity__trials_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftTrial"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    from_project_api_development_from_project_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftFromProject"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    project_source_api_development_projects__project_id__source_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                project_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    recommend_effects_api_effects_recommend_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RecommendEffectsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remix_effect_api_effects_remix_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RemixEffectIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    engines_api_engines_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    engine_paths_api_engines_paths_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    toolchain_environments_api_engines_toolchains_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    list_examples_api_examples_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    example_cover_api_examples__example_id__cover_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                example_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/webp": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_example_api_examples__example_id__preview_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                example_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remix_example_api_examples__example_id__remix_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                example_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    blender_rt_state_api_extensions_blender_rt_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    toggle_blender_rt_api_extensions_blender_rt_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PluginToggle"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_blender_rt_api_extensions_blender_rt_start_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    test_blender_rt_api_extensions_blender_rt_test_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    mcps_api_extensions_mcp_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_mcp_api_extensions_mcp_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MCPInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_mcp_api_extensions_mcp__item_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MCPInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_mcp_api_extensions_mcp__item_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    test_mcp_api_extensions_mcp__item_id__test_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    plugins_api_extensions_plugins_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    install_plugin_api_extensions_plugins_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PluginInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_plugin_api_extensions_plugins__item_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    toggle_plugin_api_extensions_plugins__item_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PluginToggle"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_plugin_api_extensions_plugins_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PluginInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    project_types_api_extensions_project_types_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    game_component_catalog_api_game_components_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    validate_game_component_api_game_components_validate_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GameComponent"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    health_api_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    knowledge_api_knowledge_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_knowledge_api_knowledge_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnowledgeInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    knowledge_sources_api_knowledge_sources_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_knowledge_source_api_knowledge_sources_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SourceInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_knowledge_source_api_knowledge_sources__source_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    patch_knowledge_source_api_knowledge_sources__source_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SourcePatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resolve_knowledge_source_api_knowledge_sources__source_id__resolve_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResolveInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    stop_knowledge_source_api_knowledge_sources__source_id__stop_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    sync_knowledge_source_api_knowledge_sources__source_id__sync_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SyncInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    knowledge_space_api_knowledge_space_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    update_knowledge_api_knowledge__item_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnowledgeInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_knowledge_api_knowledge__item_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    check_citations_api_knowledge__item_id__check_citations_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CitationCheckIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_knowledge_api_knowledge__item_id__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnowledgeRestore"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_game_wiki_api_knowledge_game_wiki_search_get: {
        parameters: {
            query: {
                platform: string;
                q: string;
                version?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_godot_wiki_api_knowledge_godot_wiki_search_get: {
        parameters: {
            query: {
                q: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_onboarding_api_onboarding_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    complete_onboarding_api_onboarding_complete_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    list_projects_api_projects_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_project_api_projects_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProjectIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_project_api_projects__pid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_project_api_projects__pid__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_project_api_projects__pid__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProjectDetails"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_artifact_api_projects__pid__artifact_get: {
        parameters: {
            query: {
                path: string;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    assets_api_projects__pid__assets_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_endpoint_api_projects__pid__avatar_animations_bakes_get: {
        parameters: {
            query?: {
                source_asset_id?: string;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_endpoint_api_projects__pid__avatar_animations_bakes_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BakeMotion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_endpoint_api_projects__pid__avatar_animations_bakes__request_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                request_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_endpoint_api_projects__pid__avatar_animations_export_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExportMotions"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    build_api_projects__pid__build_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BuildIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_canvas_api_projects__pid__canvas_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_canvas_api_projects__pid__canvas_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SaveIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_workflow_api_projects__pid__canvas__nid__character_workflow_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_workflow_api_projects__pid__canvas__nid__character_workflow_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    approve_stage_api_projects__pid__canvas__nid__character_workflow_approve_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ApproveIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    assemble_character_api_projects__pid__canvas__nid__character_workflow_assemble_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AssemblyIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_avatar_settings_api_projects__pid__canvas__nid__character_workflow_avatar_settings_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AvatarSettingsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    blender_frame_api_projects__pid__canvas__nid__character_workflow_blender_frame_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    prepare_edit_copy_api_projects__pid__canvas__nid__character_workflow_edit_copy_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EditCopyIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_character_api_projects__pid__canvas__nid__character_workflow_export_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ruojing__character_workflow__ChangeIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    submit_external_api_projects__pid__canvas__nid__character_workflow_external_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    fork_version_api_projects__pid__canvas__nid__character_workflow_fork_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ForkIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_handoff_api_projects__pid__canvas__nid__character_workflow_handoff_get: {
        parameters: {
            query: {
                method?: string;
                stage: string;
                version_id: string;
            };
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    check_import_api_projects__pid__canvas__nid__character_workflow_import_check_get: {
        parameters: {
            query: {
                asset_id: string;
                stage: string;
                tool?: ("blender" | "web" | "tripo" | "meshy" | "ue" | "unity" | "other") | null;
                version_id: string;
            };
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_parts_api_projects__pid__canvas__nid__character_workflow_parts_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    check_parts_api_projects__pid__canvas__nid__character_workflow_parts_check_get: {
        parameters: {
            query: {
                asset_id: string;
                version_id: string;
            };
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    adjust_proportions_api_projects__pid__canvas__nid__character_workflow_proportions_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProportionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    submit_render_sequence_api_projects__pid__canvas__nid__character_workflow_render_sequence_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RenderSequenceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    repair_import_api_projects__pid__canvas__nid__character_workflow_repair_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RepairIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_version_api_projects__pid__canvas__nid__character_workflow_restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ruojing__character_workflow__RestoreIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_stage_api_projects__pid__canvas__nid__character_workflow_start_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ruojing__character_workflow__StartIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    validate_character_api_projects__pid__canvas__nid__character_workflow_validate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                nid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ValidateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    apply_values_api_projects__pid__canvas_apply_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ApplyIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CanvasApplyResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    assist_api_projects__pid__canvas_assist_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AssistIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    latest_balance_api_projects__pid__canvas_balance_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CanvasBalanceReport"] | null;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_balance_api_projects__pid__canvas_balance_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BalanceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CanvasBalanceReport"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    validate_binding_api_projects__pid__canvas_binding_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BindingIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BindingResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    check_bindings_api_projects__pid__canvas_bindings_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["CompileIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    fit_replacement_api_projects__pid__canvas_blockout_fit_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FitIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    plan_blockout_api_projects__pid__canvas_blockout_plan_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlanIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compile_canvas_api_projects__pid__canvas_compile_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["CompileIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    contract_state_api_projects__pid__canvas_contract_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContractState"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compile_game_contract_api_projects__pid__canvas_contract_compile_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CompiledContract"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    design_package_api_projects__pid__canvas_design_package_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DesignPackageIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    drift_state_api_projects__pid__canvas_drift_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DriftState"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_drift_api_projects__pid__canvas_drift_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DriftRunIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DriftReport"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    compose_effect_api_projects__pid__canvas_effects_compose_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ComposeEffectIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_entity_map_api_projects__pid__canvas_entity_map_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CanvasEntityMap"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    experience_state_api_projects__pid__canvas_experience_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ExperienceState"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_experience_goal_api_projects__pid__canvas_experience_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExperienceGoal"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ExperienceGoal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    measure_experience_api_projects__pid__canvas_experience_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExperienceRunIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ExperienceReport"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    apply_experience_api_projects__pid__canvas_experience__report_id__apply_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                report_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CanvasApplyResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    extract_api_projects__pid__canvas_extract_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ExtractIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_generations_api_projects__pid__canvas_generations_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_generation_api_projects__pid__canvas_generations_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GenerateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_generation_api_projects__pid__canvas_generations__job_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resume_generation_api_projects__pid__canvas_generations__job_id__resume_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    generation_state_api_projects__pid__canvas_generations_state_get: {
        parameters: {
            query?: {
                since?: string | null;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    office_preview_api_projects__pid__canvas_office_preview_post: {
        parameters: {
            query: {
                filename: string;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    production_canvas_api_projects__pid__canvas_production_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProductionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_canvas_api_projects__pid__canvas_run_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["CanvasRunIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_canvas_telemetry_api_projects__pid__canvas_telemetry__post_id__get: {
        parameters: {
            query?: {
                /** @description 汇总窗口天数，默认采用服务端保留期。查询最多覆盖已保留的数据。 */
                retention_days?: number | null;
            };
            header?: never;
            path: {
                pid: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TelemetrySummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    validate_document_api_projects__pid__canvas_validate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SaveIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    variant_state_api_projects__pid__canvas_variants_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VariantState"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_variants_api_projects__pid__canvas_variants_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VariantCompareIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VariantComparisonReport"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    apply_canvas_variant_api_projects__pid__canvas_variants__report_id__apply__variant_id__post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                report_id: string;
                variant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VariantApplyIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VariantApplyResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_workflows_api_projects__pid__canvas_workflows_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_workflow_api_projects__pid__canvas_workflows_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ruojing__canvas_workflows__StartIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_workflow_api_projects__pid__canvas_workflows__workflow_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                workflow_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retry_workflow_api_projects__pid__canvas_workflows__workflow_id__retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                workflow_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RetryIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_workflow_api_projects__pid__canvas_workflows_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PreviewIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_commerce_api_projects__pid__commerce_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_commerce_api_projects__pid__commerce_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProductFields"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_storefront_api_projects__pid__commerce_download_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    project_game_components_api_projects__pid__components_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    install_game_component_api_projects__pid__components_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InstallGameComponent"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_game_component_api_projects__pid__components__component_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                component_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    project_game_component_manifest_api_projects__pid__components__component_id__manifest_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                component_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_component_api_projects__pid__components__component_id__preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                component_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ComponentPreviewIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    console_api_projects__pid__console_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConsoleIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_chats_api_projects__pid__conversations_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_chat_api_projects__pid__conversations_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateChat"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    activate_chat_api_projects__pid__conversations__cid__activate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_chat_api_projects__pid__conversations__cid__search_get: {
        parameters: {
            query: {
                cursor?: string | null;
                limit?: number;
                q: string;
            };
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delivery_api_projects__pid__delivery_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    doctor_api_projects__pid__doctor_get: {
        parameters: {
            query?: {
                role?: string | null;
                scope?: "expert" | "team" | "canvas" | "agent";
                task?: "auto" | "playtest" | "blender" | "engine";
                team_id?: string | null;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_project_api_projects__pid__download_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_tuning_api_projects__pid__example_tuning_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_tuning_api_projects__pid__example_tuning_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BallSpeed"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_tuning_api_projects__pid__example_tuning_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BallSpeed"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_tuning_api_projects__pid__example_tuning_undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TuningRevision"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    file_api_projects__pid__file_get: {
        parameters: {
            query: {
                path: string;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_file_api_projects__pid__file_put: {
        parameters: {
            query: {
                path: string;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FileIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    files_api_projects__pid__files_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_game_tuning_api_projects__pid__game_tuning_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_game_tuning_api_projects__pid__game_tuning_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SaveTuning"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_game_tuning_api_projects__pid__game_tuning_undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TuningRevision"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_image_api_projects__pid__images_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImageIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    import_local_model_api_projects__pid__imports_local_model_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LocalModelIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_feedback_api_projects__pid__iterations_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_feedback_api_projects__pid__iterations_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FeedbackIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    next_iteration_api_projects__pid__iterations__identity__draft_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    memories_api_projects__pid__memories_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_memory_api_projects__pid__memories_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MemoryCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_memory_api_projects__pid__memories__mid__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                mid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MemoryIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    dream_api_projects__pid__memories_dream_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    dreams_api_projects__pid__memories_dreams_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_dream_api_projects__pid__memories_dreams__did__undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                did: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    im_message_api_projects__pid__messages_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Submission"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_model_api_projects__pid__models_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    native_play_status_api_projects__pid__native_play_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    launch_native_play_api_projects__pid__native_play_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_page_api_projects__pid__pages_export_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PageExportIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_page_api_projects__pid__pages_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PageIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    playtest_baselines_api_projects__pid__playtest_baselines_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pin_baseline_api_projects__pid__playtest_baselines_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BaselineSource"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    replace_baseline_api_projects__pid__playtest_baselines__baseline_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                baseline_id: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BaselineReplacement"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    record_baseline_api_projects__pid__playtest_baselines_record_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RecordedBaselineIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_playtest_regression_api_projects__pid__playtest_regression_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_playtest_regression_api_projects__pid__playtest_regression_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegressionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    playtest_api_projects__pid__playtests_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlayScenario"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    playtest_frame_api_projects__pid__playtests__evidence_id__frames__frame__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                evidence_id: string;
                frame: number;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_url_api_projects__pid__preview_get: {
        parameters: {
            query?: {
                snapshot?: boolean;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    promo_info_api_projects__pid__promo_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    capture_api_projects__pid__promo_captures_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CaptureIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    poster_api_projects__pid__promo_poster_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PosterIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publication_info_api_projects__pid__publication_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_publication_api_projects__pid__publication_download_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PublicationIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reports_api_projects__pid__reports_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    report_api_projects__pid__reports__name__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                name: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rule_checks_api_projects__pid__rule_checks_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RuleSuite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_runs_api_projects__pid__runs_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_run_api_projects__pid__runs_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Submission"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    active_runs_api_projects__pid__runs_active_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    runs_page_api_projects__pid__runs_page_get: {
        parameters: {
            query?: {
                conversation_id?: string | null;
                cursor?: string | null;
                limit?: number;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    schedules_api_projects__pid__schedules_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_schedule_api_projects__pid__schedules_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ScheduleInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_schedule_api_projects__pid__schedules__identity__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    patch_schedule_api_projects__pid__schedules__identity__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SchedulePatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_speech_api_projects__pid__speech_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpeechInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    template_sources_api_projects__pid__template_sources_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_template_api_projects__pid__templates_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TemplateCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    template_draft_api_projects__pid__templates_draft_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TemplateSelection"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_project_api_projects__pid__transfer_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_undo_api_projects__pid__undo_run_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_run_api_projects__pid__undo_run_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UndoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_asset_api_projects__pid__uploads_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UploadIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    usage_api_projects__pid__usage_get: {
        parameters: {
            query?: {
                limit?: number;
            };
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    verify_api_projects__pid__verifications_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VerificationIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    versions_api_projects__pid__versions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    version_api_projects__pid__versions__vid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                vid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    fork_version_api_projects__pid__versions__vid__fork_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                vid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_api_projects__pid__versions__vid__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
                vid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ruojing__history_api__RestoreIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    workspace_api_projects__pid__workspace_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_workspace_api_projects__pid__workspace_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    failure_patterns_api_projects__pid__workspace_failure_patterns_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    failure_candidate_api_projects__pid__workspace_failure_patterns__identity__candidate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FailureCandidateInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    skill_candidates_api_projects__pid__workspace_skill_candidates_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_candidate_api_projects__pid__workspace_skill_candidates_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CandidateInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    evaluate_candidate_api_projects__pid__workspace_skill_candidates__cid__evaluate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EvaluationInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publish_candidate_api_projects__pid__workspace_skill_candidates__cid__publish_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CandidateAction"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    candidate_report_api_projects__pid__workspace_skill_candidates__cid__report_get: {
        parameters: {
            query?: {
                evaluation_id?: string | null;
            };
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resume_candidate_api_projects__pid__workspace_skill_candidates__cid__resume_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cid: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CandidateAction"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_skill_api_projects__pid__workspace_skills_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceSkillInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_skill_api_projects__pid__workspace_skills__identity__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WorkspaceSkillInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_skill_api_projects__pid__workspace_skills__identity__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_skill_api_projects__pid__workspace_skills__identity__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillRestore"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    skill_versions_api_projects__pid__workspace_skills__identity__versions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    distill_skill_api_projects__pid__workspace_skills_distill_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                pid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DistillInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    open_project_api_projects_open_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProjectOpen"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    import_project_api_projects_transfer_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    providers_api_providers_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    export_gallery_api_publications_gallery_download_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GalleryIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    roles_api_roles_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    get_run_api_runs__rid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_run_api_runs__rid__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_events_api_runs__rid__events_get: {
        parameters: {
            query?: {
                before_seq?: number | null;
                limit?: number;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resource_api_runs__rid__mcp_apps__aid__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                aid: string;
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    prepare_api_runs__rid__mcp_apps__aid__requests_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                aid: string;
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AppCall"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    decide_api_runs__rid__mcp_apps__aid__requests__call_id__decision_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                aid: string;
                call_id: string;
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AppDecision"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pause_run_api_runs__rid__pause_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_permissions_api_runs__rid__permissions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    decide_plan_api_runs__rid__plan_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlanDecisionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_replay_api_runs__rid__replay_get: {
        parameters: {
            query?: {
                paged?: boolean;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_replay_page_api_runs__rid__replay_page_get: {
        parameters: {
            query: {
                boundary: number;
                digest: string;
                length: number;
                offset: number;
            };
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resume_run_api_runs__rid__resume_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResumeIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    steer_run_api_runs__rid__steering_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SteeringIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    withdraw_steering_api_runs__rid__steering__sid__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
                sid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_steering_api_runs__rid__steering__sid__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
                sid: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SteeringUpdateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    task_changes_api_runs__rid__tasks__tid__changes_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                rid: string;
                tid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    runtime_capabilities_api_runtime_capabilities_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: components["schemas"]["RuntimeContract"];
                    };
                };
            };
        };
    };
    runtime_overview_api_runtime_overview_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    rebuild_run_index_api_runtime_run_index_rebuild_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    get_settings_api_settings_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    put_settings_api_settings_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": {
                    [key: string]: unknown;
                };
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    default_settings_api_settings_defaults_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    export_settings_api_settings_export_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    test_model_api_settings_model_test_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelTest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    models_api_settings_models_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    preview_speech_api_settings_tts_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpeechInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "audio/mpeg": string;
                    "audio/wav": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    assets_api_skill_market_assets_get: {
        parameters: {
            query?: {
                keyword?: string;
                mine?: boolean;
                order_by?: "install_count" | "update_time" | "create_time";
                page?: number;
                page_size?: number;
                plugin_type?: "" | "skill" | "swarmskill" | "agent-plugin" | "system-plugin" | "agent-connector" | "agent-mcp" | "agent-template" | "agent-group" | "agent-expert" | "agent-expert-group";
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    detail_api_skill_market_assets__asset_id__versions__version__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset_id: string;
                version: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    configuration_api_skill_market_config_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    save_configuration_api_skill_market_config_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillMarketSettings"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_version_api_skill_market_delete_version_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DeleteVersion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_api_skill_market_download_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Selection"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    install_api_skill_market_install_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Install"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_login_api_skill_market_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    login_status_api_skill_market_login__identity__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_login_api_skill_market_login__identity__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_api_skill_market_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Selection"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publish_api_skill_market_publish_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Publish"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    test_connection_api_skill_market_test_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    updates_api_skill_market_updates_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    skills_api_skills_get: {
        parameters: {
            query?: {
                project_id?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_skill_api_skills_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    toggle_pack_skills_api_skills_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PackSkillToggle"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_skill_api_skills__item_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_skill_api_skills__item_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    toggle_skill_api_skills__item_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillToggle"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_skill_api_skills__item_id__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillRestore"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    skill_versions_api_skills__item_id__versions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_skillhub_api_skills_skillhub_export_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SkillHubExport"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_storage_api_storage_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    clean_storage_api_storage_clean_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    teams_api_teams_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    create_team_api_teams_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TeamInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_team_api_teams__item_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TeamInput"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_team_api_teams__item_id__delete: {
        parameters: {
            query: {
                version: number;
            };
            header?: never;
            path: {
                item_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    templates_api_templates_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    template_api_templates__identity__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_template_api_templates__identity__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    template_cover_api_templates__identity__cover_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/webp": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_template_api_templates__identity__preview_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remix_template_api_templates__identity__remix_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identity: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TemplateRemix"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    public_gallery_community_play__get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "text/html": string;
                };
            };
        };
    };
    share_current_community_play__post_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    share_current_community_play__post_id___get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    leaderboard_community_play__post_id__player_boards__board__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                board: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    submit_score_community_play__post_id__player_boards__board__post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                board: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Score"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    login_community_play__post_id__player_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Credentials"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    current_player_community_play__post_id__player_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    register_community_play__post_id__player_register_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Credentials"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    current_room_community_play__post_id__player_room_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_room_community_play__post_id__player_rooms_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateRoom"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_room_community_play__post_id__player_rooms__code__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                code: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StateWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    join_room_community_play__post_id__player_rooms__code__join_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                code: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    leave_room_community_play__post_id__player_rooms__code__membership_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                code: string;
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_saves_community_play__post_id__player_saves_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    load_save_community_play__post_id__player_saves__slot__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                slot: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    store_save_community_play__post_id__player_saves__slot__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                slot: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StateWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    logout_community_play__post_id__player_session_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    record_telemetry_community_play__post_id__player_telemetry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TelemetryEvent"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: boolean;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_telemetry_summary_community_play__post_id__player_telemetry_summary_get: {
        parameters: {
            query?: {
                /** @description 汇总窗口天数，默认采用服务端保留期。查询最多覆盖已保留的数据。 */
                retention_days?: number | null;
            };
            header?: never;
            path: {
                post_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TelemetrySummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    share_release_community_play__post_id__releases__release_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                release_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    share_release_community_play__post_id__releases__release_id___get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: string;
                release_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    read_release_asset_community_play__post_id__releases__release_id___asset__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                asset: string;
                post_id: string;
                release_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    player_host_community_play_sdk_host_js_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    player_css_community_play_sdk_player_css_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    player_sdk_community_play_sdk_player_js_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
        };
    };
    project_file_files__pid___path__get: {
        parameters: {
            query?: {
                download?: boolean;
            };
            header?: never;
            path: {
                path: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    play_play__pid___path__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                path: string;
                pid: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
