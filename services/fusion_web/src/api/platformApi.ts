import {
  buildApiPath,
  jsonHeaders,
  readJson,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiCapabilities,
  ApiChemInspection,
  ApiComputeMetrics,
  ApiCustomInstruction,
  ApiProtocolItem,
  ApiProtocolLaunchResponse,
  ApiSearchResult,
  ApiSkillItem,
  ApiTemplate,
  ApiUserPreferences,
  OpenApiBuiltinSkillToggleRequest,
  OpenApiChemInspectRequest,
  OpenApiCreateTemplateRequest,
  OpenApiCustomInstructionCreateRequest,
  OpenApiCustomInstructionUpdateRequest,
  OpenApiProtocolLaunchRequest,
  OpenApiUserPreferencesUpdateRequest,
  OpenApiUserSkillCreateRequest,
  OpenApiUserSkillUpdateRequest,
} from './types';

export function createPlatformApi(http: FusionHttpClient) {
  return {
    async getCapabilities(): Promise<ApiCapabilities> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/capabilities'))),
        'Capabilities load',
      );
      return (await readJson(response)) as unknown as ApiCapabilities;
    },

    async listTemplates(): Promise<ApiTemplate[]> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/templates'))),
        'Template list',
      );
      const data = await readJson(response);
      return Array.isArray(data.templates) ? (data.templates as ApiTemplate[]) : [];
    },

    async createTemplate(
      title: string,
      prompt: string,
      description?: string,
      category?: string,
    ): Promise<{ id: string; title?: string }> {
      const body: OpenApiCreateTemplateRequest = {
        title,
        prompt,
        description: description ?? '',
        category,
      };
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/templates')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Create template',
      );
      return readJson(response) as Promise<{ id: string; title?: string }>;
    },

    async deleteTemplate(templateId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/templates/{template_id}', { template_id: templateId })),
          { method: 'DELETE' },
        ),
        'Delete template',
      );
    },

    async search(
      query: string,
      scope: 'all' | 'task' | 'file' | 'project' = 'all',
      limit = 30,
    ): Promise<ApiSearchResult[]> {
      const params = new URLSearchParams({ q: query, scope, limit: String(limit) });
      const response = await requireOk(
        await http.fetch(http.url(`${buildApiPath('/api/v1/search')}?${params.toString()}`)),
        'Global search',
      );
      const data = await readJson(response);
      return Array.isArray(data.results) ? (data.results as ApiSearchResult[]) : [];
    },

    async getPreferences(): Promise<{
      preferences: ApiUserPreferences;
      instructions: ApiCustomInstruction[];
    }> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/preferences'))),
        'Preferences load',
      );
      return (await readJson(response)) as unknown as {
        preferences: ApiUserPreferences;
        instructions: ApiCustomInstruction[];
      };
    },

    async updatePreferences(
      patch: Partial<Omit<ApiUserPreferences, 'updated_at'>>,
    ): Promise<ApiUserPreferences> {
      const body: OpenApiUserPreferencesUpdateRequest = patch;
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/preferences')), {
          method: 'PUT',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Preferences save',
      );
      return (await readJson(response)).preferences as ApiUserPreferences;
    },

    async createInstruction(payload: {
      title: string;
      content: string;
      enabled?: boolean;
    }): Promise<ApiCustomInstruction> {
      const body: Partial<OpenApiCustomInstructionCreateRequest> &
        Pick<OpenApiCustomInstructionCreateRequest, 'title' | 'content'> = payload;
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/instructions')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Instruction create',
      );
      return (await readJson(response)).instruction as ApiCustomInstruction;
    },

    async updateInstruction(
      instructionId: string,
      patch: Partial<{ title: string; content: string; enabled: boolean; order_index: number }>,
    ): Promise<ApiCustomInstruction> {
      const body: OpenApiCustomInstructionUpdateRequest = patch;
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/instructions/{instruction_id}', {
              instruction_id: instructionId,
            }),
          ),
          {
            method: 'PATCH',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Instruction update',
      );
      return (await readJson(response)).instruction as ApiCustomInstruction;
    },

    async deleteInstruction(instructionId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/instructions/{instruction_id}', {
              instruction_id: instructionId,
            }),
          ),
          { method: 'DELETE' },
        ),
        'Instruction delete',
      );
    },

    async listSkills(): Promise<{ builtin_skills: ApiSkillItem[]; user_skills: ApiSkillItem[] }> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/skills'))),
        'Skills load',
      );
      return (await readJson(response)) as unknown as {
        builtin_skills: ApiSkillItem[];
        user_skills: ApiSkillItem[];
      };
    },

    async getBuiltinSkill(skillId: string): Promise<ApiSkillItem> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/skills/builtin/{skill_id}', { skill_id: skillId })),
        ),
        'Built-in skill load',
      );
      return (await readJson(response)).skill as ApiSkillItem;
    },

    async toggleBuiltinSkill(
      skillId: string,
      enabled: boolean,
    ): Promise<{ id: string; enabled: boolean }> {
      const body: OpenApiBuiltinSkillToggleRequest = { enabled };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/skills/builtin/{skill_id}', { skill_id: skillId })),
          {
            method: 'PATCH',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Built-in skill toggle',
      );
      return (await readJson(response)) as unknown as { id: string; enabled: boolean };
    },

    async createSkill(payload: {
      slug?: string;
      name: string;
      description?: string;
      category?: string;
      content: string;
      enabled?: boolean;
    }): Promise<ApiSkillItem> {
      const body: Partial<OpenApiUserSkillCreateRequest> &
        Pick<OpenApiUserSkillCreateRequest, 'name' | 'content'> = payload;
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/skills')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Skill create',
      );
      return (await readJson(response)).skill as ApiSkillItem;
    },

    async updateSkill(
      skillId: string,
      patch: Partial<{
        slug: string;
        name: string;
        description: string;
        category: string;
        content: string;
        enabled: boolean;
      }>,
    ): Promise<ApiSkillItem> {
      const body: OpenApiUserSkillUpdateRequest = patch;
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/skills/{skill_id}', { skill_id: skillId })),
          {
            method: 'PATCH',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Skill update',
      );
      return (await readJson(response)).skill as ApiSkillItem;
    },

    async deleteSkill(skillId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/skills/{skill_id}', { skill_id: skillId })),
          { method: 'DELETE' },
        ),
        'Skill delete',
      );
    },

    async getComputeMetrics(): Promise<ApiComputeMetrics> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/compute/metrics'))),
        'Compute metrics load',
      );
      return (await readJson(response)) as unknown as ApiComputeMetrics;
    },

    async inspectMolecule(smiles: string, name?: string): Promise<ApiChemInspection> {
      const body: OpenApiChemInspectRequest = { smiles, ...(name ? { name } : {}) };
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/chem/inspect')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Molecule RDKit inspection',
      );
      return (await readJson(response)) as unknown as ApiChemInspection;
    },

    async listProtocols(): Promise<ApiProtocolItem[]> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/protocols'))),
        'Protocols catalog load',
      );
      const data = await readJson(response);
      return Array.isArray(data.protocols) ? (data.protocols as ApiProtocolItem[]) : [];
    },

    async launchProtocol(
      protocolId: string,
      payload: {
        project_id?: string | null;
        title?: string;
        use_demo_cohort?: boolean;
        matrix_project_file_id?: string | null;
        metadata_project_file_id?: string | null;
        parameters?: Record<string, unknown>;
      },
    ): Promise<ApiProtocolLaunchResponse> {
      const body: Partial<OpenApiProtocolLaunchRequest> = payload;
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/protocols/{protocol_id}/launch', { protocol_id: protocolId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Launch executable protocol',
      );
      return (await readJson(response)) as unknown as ApiProtocolLaunchResponse;
    },
  };
}
