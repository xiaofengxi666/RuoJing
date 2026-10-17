// Auto-generated from FastAPI OpenAPI schema by core/scripts/export_openapi_types.py.
// Do not edit by hand; run `npm run generate:types` in web/ or `python core/scripts/export_openapi_types.py`.

export type ApplyIn = {
  changes: ChangeIn[]
  label?: string
}

export type AssistIn = {
  instruction: string
  nodes: Node[]
  context?: string
}

export type AttachmentIn = {
  kind: "asset" | "file"
  ref: string
}

export type BuildIn = {
  action: "validate" | "run" | "export"
  target?: string | null
}

export type CallResolution = {
  session_id: string
  key: string
  decision: "retry" | "skip"
}

export type CanvasDoc = {
  version?: 1
  nodes?: Node[]
  edges?: Edge[]
  viewport?: Viewport | null
  removed?: Removed[]
}

export type ChangeIn = {
  id: string
  file: string
  anchor: string
  kind: "number" | "boolean"
  value: boolean | number
}

export type CitationCheckIn = {
  expected_version: number
}

export type CommentIn = {
  content: string
}

export type ConsoleIn = {
  level?: "log" | "warn" | "error"
  message?: string
  source?: string
  line?: number
}

export type ContextPreview = {
  project_id?: string | null
  prompt: string
  knowledge_enabled?: boolean
}

export type DistillInput = {
  run_id: string
}

export type Edge = {
  id: string
  from: string
  to: string
}

export type FileIn = {
  content: string
  expected_revision: string
}

export type HTTPValidationError = {
  detail?: ValidationError[]
}

export type ImageIn = {
  prompt: string
  purpose?: "concept" | "sprite" | "texture" | "ui" | "background" | "icon"
  size?: string
  provider?: string | null
  style?: string
}

export type KnowledgeInput = {
  title: string
  content: string
  source?: string
  tags?: string[]
  roles?: string[]
  engines?: string[]
  project_id?: string | null
  status?: "draft" | "published" | "archived"
  expected_version?: number | null
}

export type KnowledgeRestore = {
  version: number
  expected_version: number
}

export type MCPInput = {
  name: string
  description: string
  enabled?: boolean
  expected_version?: number | null
  transport?: "http" | "stdio"
  url?: string
  command?: string
  args?: string[]
  env?: Record<string, string>
  headers?: Record<string, string>
  roles?: string[]
}

export type MemoryCreate = {
  text: string
  kind?: "decision" | "correction" | "failure" | "rejected"
}

export type MemoryIn = {
  enabled?: boolean | null
  state?: "active" | "resolved" | "superseded" | null
  text?: string | null
  expected_revision?: number | null
  restore_revision?: number | null
  confirm?: true | null
}

export type ModelIn = {
  mode: "parametric" | "text" | "image"
  prompt?: string
  image_asset_id?: string | null
  provider?: string | null
  spec?: ModelSpec | null
}

export type ModelMaterial = {
  id: string
  color: unknown[]
  roughness?: number
  metallic?: number
  emission?: number
  alpha?: number
}

export type ModelPart = {
  id: string
  shape: "box" | "cylinder" | "sphere" | "torus" | "cone" | "capsule" | "hemisphere" | "tube"
  size: unknown[]
  position: unknown[]
  rotation?: unknown[]
  material?: string | null
  bevel?: number
  segments?: number
  wall?: number | null
  array?: PartArray | null
  cutter?: boolean
  cut_by?: string[]
}

export type ModelSpec = {
  title: string
  description: string
  materials: ModelMaterial[]
  parts: ModelPart[]
  origin?: "ground_center" | "center"
}

export type ModelTest = {
  base_url: string
  api_key: string
  model: string
}

export type Node = {
  id: string
  type: "game" | "params" | "entity" | "level" | "rule" | "note"
  name: string
  x: number
  y: number
  collapsed?: boolean
  data: Record<string, unknown>
  synced?: Record<string, unknown> | null
}

export type PackSkillToggle = {
  ids: string[]
  enabled: boolean
}

export type PairIn = {
  code: string
}

export type PartArray = {
  count: number
  offset: unknown[]
}

export type PlanDecisionIn = {
  action: "approve" | "revise"
  feedback?: string
  answers?: Record<string, number>
}

export type PluginInput = {
  name: string
  description: string
  version?: string
  skills: SkillInput[]
}

export type PluginToggle = {
  enabled: boolean
  expected_version: number
}

export type PostIn = {
  title: string
  description: string
  project_id: string
  tags?: string[]
}

export type ProductFields = {
  title: string
  description?: string
  price_cents: number
  support: string
}

export type ProjectDetails = {
  name: string
  description?: string
}

export type ProjectIn = {
  name: string
  description?: string
  engine: "godot" | "web" | "cocos" | "unity" | "unreal"
  dimension: "2d" | "3d"
  quality?: "high" | "medium" | "low" | null
  parent_directory?: string | null
}

export type ProjectOpen = {
  name: string
  description?: string
  engine: "godot" | "web" | "cocos" | "unity" | "unreal"
  dimension: "2d" | "3d"
  quality?: "high" | "medium" | "low" | null
  directory: string
}

export type Removed = {
  type: "game" | "params" | "entity" | "level" | "rule" | "note"
  name: string
  summary?: string
}

export type ResolveInput = {
  expected_version: number
  path: string
  action: "use_source" | "keep_local" | "resume"
}

export type ResourceIn = {
  path: string
}

export type RestoreIn = {
  expected_revision: string
}

export type ResumeIn = {
  resolutions?: CallResolution[]
}

export type RunInput = {
  prompt: string
  mode?: "auto" | "team" | "expert"
  role?: string | null
  team_id?: string | null
  skill_ids?: string[] | null
  quality?: "high" | "medium" | "low" | null
  review_plan?: boolean
  goal_mode?: boolean
  knowledge_enabled?: boolean
  attachments?: AttachmentIn[]
}

export type SaveIn = {
  doc: CanvasDoc
  expected_revision?: string | null
}

export type ScheduleInput = {
  name: string
  task: RunInput
  start_at: string
  interval_seconds?: number
  max_runs?: number
}

export type SchedulePatch = {
  enabled: boolean
  expected_version: number
}

export type SkillInput = {
  name: string
  description: string
  instructions: string
  roles?: string[]
  engines?: string[]
  enabled?: boolean
  activation?: "always" | "on_demand"
  expected_version?: number | null
}

export type SkillToggle = {
  enabled: boolean
}

export type SourceInput = {
  name: string
  provider?: "local" | "github" | "juejin" | "atomgit" | "feishu"
  root_dir?: string
  url?: string
  ref?: string
  subdir?: string
  article_urls?: string[]
  author_url?: string
  max_articles?: number
  app_id?: string
  app_secret?: string
  token?: string
  project_id?: string | null
  tags?: string[]
  roles?: string[]
  engines?: string[]
  auto_publish?: boolean
  use_enabled?: boolean
  interval_seconds?: number
}

export type SourcePatch = {
  expected_version: number
  use_enabled?: boolean | null
  auto_publish?: boolean | null
  interval_seconds?: number | null
  token?: string | null
  app_id?: string | null
  app_secret?: string | null
}

export type SteeringIn = {
  text: string
  request_id: string
}

export type SteeringUpdateIn = {
  text: string
}

export type Submission = {
  prompt: string
  mode?: "auto" | "team" | "expert"
  role?: string | null
  team_id?: string | null
  skill_ids?: string[] | null
  quality?: "high" | "medium" | "low" | null
  review_plan?: boolean
  goal_mode?: boolean
  knowledge_enabled?: boolean
  attachments?: AttachmentIn[]
  request_id?: string | null
  channel?: "web" | "cli" | "im" | "mcp"
}

export type SyncInput = {
  expected_version: number
}

export type TeamInput = {
  name: string
  description: string
  enabled?: boolean
  expected_version?: number | null
  engine?: "godot" | "web" | "cocos" | "unity" | "unreal"
  instructions?: string
  members: TeamMember[]
  skill_ids?: string[]
}

export type TeamMember = {
  role: string
  instructions?: string
}

export type UploadIn = {
  name: string
  data: string
}

export type ValidationError = {
  loc: (string | number)[]
  msg: string
  type: string
  input?: unknown
  ctx?: Record<string, unknown>
}

export type Viewport = {
  x: number
  y: number
  zoom: number
}

export type WorkspaceSkillInput = {
  name: string
  description: string
  instructions: string
  roles?: string[]
  engines?: string[]
  enabled?: boolean
  activation?: "always" | "on_demand"
  expected_version?: number | null
  source_run_id?: string | null
}

export type WorkspaceUpdate = {
  shared_skills?: boolean
  shared_memory?: boolean
  shared_knowledge?: boolean
  shared_mcps?: boolean
  expected_version: number
  auto_dream?: boolean | null
}

export interface ApiEndpoints {
  "/api/access/pair": {
    POST: { request: PairIn; response: unknown }
  }
  "/api/access/url": {
    POST: { request: ResourceIn; response: unknown }
  }
  "/api/community/posts": {
    GET: { request: never; response: unknown }
    POST: { request: PostIn; response: unknown }
  }
  "/api/community/posts/{post_id}": {
    DELETE: { request: never; response: unknown }
    GET: { request: never; response: unknown }
  }
  "/api/community/posts/{post_id}/comments": {
    GET: { request: never; response: unknown }
    POST: { request: CommentIn; response: unknown }
  }
  "/api/community/posts/{post_id}/like": {
    POST: { request: never; response: unknown }
  }
  "/api/context/preview": {
    POST: { request: ContextPreview; response: unknown }
  }
  "/api/engines": {
    GET: { request: never; response: unknown }
  }
  "/api/engines/paths": {
    GET: { request: never; response: unknown }
  }
  "/api/examples": {
    GET: { request: never; response: unknown }
  }
  "/api/examples/{example_id}/remix": {
    POST: { request: never; response: unknown }
  }
  "/api/extensions/mcp": {
    GET: { request: never; response: unknown }
    POST: { request: MCPInput; response: unknown }
  }
  "/api/extensions/mcp/{item_id}": {
    DELETE: { request: never; response: unknown }
    PUT: { request: MCPInput; response: unknown }
  }
  "/api/extensions/mcp/{item_id}/test": {
    POST: { request: never; response: unknown }
  }
  "/api/extensions/plugins": {
    GET: { request: never; response: unknown }
    POST: { request: PluginInput; response: unknown }
  }
  "/api/extensions/plugins/{item_id}": {
    DELETE: { request: never; response: unknown }
    PATCH: { request: PluginToggle; response: unknown }
  }
  "/api/health": {
    GET: { request: never; response: unknown }
  }
  "/api/knowledge": {
    GET: { request: never; response: unknown }
    POST: { request: KnowledgeInput; response: unknown }
  }
  "/api/knowledge-sources": {
    GET: { request: never; response: unknown }
    POST: { request: SourceInput; response: unknown }
  }
  "/api/knowledge-sources/{source_id}": {
    DELETE: { request: never; response: unknown }
    PATCH: { request: SourcePatch; response: unknown }
  }
  "/api/knowledge-sources/{source_id}/resolve": {
    POST: { request: ResolveInput; response: unknown }
  }
  "/api/knowledge-sources/{source_id}/stop": {
    POST: { request: never; response: unknown }
  }
  "/api/knowledge-sources/{source_id}/sync": {
    POST: { request: SyncInput; response: unknown }
  }
  "/api/knowledge-space": {
    GET: { request: never; response: unknown }
  }
  "/api/knowledge/{item_id}": {
    DELETE: { request: never; response: unknown }
    PUT: { request: KnowledgeInput; response: unknown }
  }
  "/api/knowledge/{item_id}/check-citations": {
    POST: { request: CitationCheckIn; response: unknown }
  }
  "/api/knowledge/{item_id}/restore": {
    POST: { request: KnowledgeRestore; response: unknown }
  }
  "/api/projects": {
    GET: { request: never; response: unknown }
    POST: { request: ProjectIn; response: unknown }
  }
  "/api/projects/open": {
    POST: { request: ProjectOpen; response: unknown }
  }
  "/api/projects/{pid}": {
    DELETE: { request: never; response: unknown }
    GET: { request: never; response: unknown }
    PATCH: { request: ProjectDetails; response: unknown }
  }
  "/api/projects/{pid}/artifact": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/assets": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/build": {
    POST: { request: BuildIn; response: unknown }
  }
  "/api/projects/{pid}/canvas": {
    GET: { request: never; response: unknown }
    PUT: { request: SaveIn; response: unknown }
  }
  "/api/projects/{pid}/canvas/apply": {
    POST: { request: ApplyIn; response: unknown }
  }
  "/api/projects/{pid}/canvas/assist": {
    POST: { request: AssistIn; response: unknown }
  }
  "/api/projects/{pid}/canvas/extract": {
    POST: { request: never; response: unknown }
  }
  "/api/projects/{pid}/commerce": {
    GET: { request: never; response: unknown }
    PUT: { request: ProductFields; response: unknown }
  }
  "/api/projects/{pid}/commerce/download": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/console": {
    POST: { request: ConsoleIn; response: unknown }
  }
  "/api/projects/{pid}/download": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/file": {
    GET: { request: never; response: unknown }
    PUT: { request: FileIn; response: unknown }
  }
  "/api/projects/{pid}/files": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/images": {
    POST: { request: ImageIn; response: unknown }
  }
  "/api/projects/{pid}/memories": {
    GET: { request: never; response: unknown }
    POST: { request: MemoryCreate; response: unknown }
  }
  "/api/projects/{pid}/memories/dream": {
    POST: { request: never; response: unknown }
  }
  "/api/projects/{pid}/memories/dreams": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/memories/dreams/{did}/undo": {
    POST: { request: never; response: unknown }
  }
  "/api/projects/{pid}/memories/{mid}": {
    PATCH: { request: MemoryIn; response: unknown }
  }
  "/api/projects/{pid}/messages": {
    POST: { request: Submission; response: unknown }
  }
  "/api/projects/{pid}/models": {
    POST: { request: ModelIn; response: unknown }
  }
  "/api/projects/{pid}/preview": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/reports": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/reports/{name}": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/runs": {
    GET: { request: never; response: unknown }
    POST: { request: Submission; response: unknown }
  }
  "/api/projects/{pid}/schedules": {
    GET: { request: never; response: unknown }
    POST: { request: ScheduleInput; response: unknown }
  }
  "/api/projects/{pid}/schedules/{identity}": {
    DELETE: { request: never; response: unknown }
    PATCH: { request: SchedulePatch; response: unknown }
  }
  "/api/projects/{pid}/uploads": {
    POST: { request: UploadIn; response: unknown }
  }
  "/api/projects/{pid}/usage": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/versions": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/versions/{vid}": {
    GET: { request: never; response: unknown }
  }
  "/api/projects/{pid}/versions/{vid}/restore": {
    POST: { request: RestoreIn; response: unknown }
  }
  "/api/projects/{pid}/workspace": {
    GET: { request: never; response: unknown }
    PUT: { request: WorkspaceUpdate; response: unknown }
  }
  "/api/projects/{pid}/workspace/skills": {
    POST: { request: WorkspaceSkillInput; response: unknown }
  }
  "/api/projects/{pid}/workspace/skills/distill": {
    POST: { request: DistillInput; response: unknown }
  }
  "/api/projects/{pid}/workspace/skills/{identity}": {
    DELETE: { request: never; response: unknown }
    PUT: { request: WorkspaceSkillInput; response: unknown }
  }
  "/api/providers": {
    GET: { request: never; response: unknown }
  }
  "/api/roles": {
    GET: { request: never; response: unknown }
  }
  "/api/runs/{rid}": {
    GET: { request: never; response: unknown }
  }
  "/api/runs/{rid}/cancel": {
    POST: { request: never; response: unknown }
  }
  "/api/runs/{rid}/plan": {
    POST: { request: PlanDecisionIn; response: unknown }
  }
  "/api/runs/{rid}/resume": {
    POST: { request: ResumeIn; response: unknown }
  }
  "/api/runs/{rid}/steering": {
    POST: { request: SteeringIn; response: unknown }
  }
  "/api/runs/{rid}/steering/{sid}": {
    DELETE: { request: never; response: unknown }
    PATCH: { request: SteeringUpdateIn; response: unknown }
  }
  "/api/settings": {
    GET: { request: never; response: unknown }
    PUT: { request: Record<string, unknown>; response: unknown }
  }
  "/api/settings/defaults": {
    GET: { request: never; response: unknown }
  }
  "/api/settings/export": {
    GET: { request: never; response: unknown }
  }
  "/api/settings/model/test": {
    POST: { request: ModelTest; response: unknown }
  }
  "/api/settings/models": {
    GET: { request: never; response: unknown }
  }
  "/api/skills": {
    GET: { request: never; response: unknown }
    PATCH: { request: PackSkillToggle; response: unknown }
    POST: { request: SkillInput; response: unknown }
  }
  "/api/skills/{item_id}": {
    DELETE: { request: never; response: unknown }
    PATCH: { request: SkillToggle; response: unknown }
    PUT: { request: SkillInput; response: unknown }
  }
  "/api/storage": {
    GET: { request: never; response: unknown }
  }
  "/api/storage/clean": {
    POST: { request: never; response: unknown }
  }
  "/api/teams": {
    GET: { request: never; response: unknown }
    POST: { request: TeamInput; response: unknown }
  }
  "/api/teams/{item_id}": {
    DELETE: { request: never; response: unknown }
    PUT: { request: TeamInput; response: unknown }
  }
  "/files/{pid}/{path}": {
    GET: { request: never; response: unknown }
  }
  "/play/{pid}/{path}": {
    GET: { request: never; response: unknown }
  }
}
