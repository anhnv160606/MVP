// Phiếu khảo sát của một project (M46): một trạng thái dùng chung cho phiếu đầy đủ (tab Review) và thẻ
// trong chat. Mỗi câu kỹ sư trả lời được lưu nháp ngay; nộp vẫn là nút của kỹ sư.
import { carryOver, createState, renderSurvey, renderSurveyCard } from "./questionnaire.js";

const SAVE_AFTER_MS = 400;

/** `onSubmitted()` chạy sau khi nộp xong. */
export function createSurvey({ $, api, report, refresh, onSubmitted }) {
  let key = ""; // project + model + lần nộp: đổi thì nạp lại phiếu
  let survey = null; // {template, state, draft, projectId, full, card}
  let unsaved = new Map();
  let saving = Promise.resolve();
  let timer = 0;
  let version = null;

  const base = (projectId) => `/projects/${projectId}/questionnaire`;

  async function load(projectId, stageKey) {
    const wanted = `${projectId}|${stageKey}`;
    if (projectId === (survey && survey.projectId)) await flush();
    const template = key === wanted && survey ? survey.template : (await api(`${base(projectId)}/template`)).data;
    if (template.mode !== "survey") {
      clear();
      return { template, survey: null };
    }
    let submitted = null;
    if (template.current_revision) {
      const context = await api(`${base(projectId)}/load-context`).catch(() => ({}));
      submitted = context.data && context.data.survey;
    }
    const found = await api(`${base(projectId)}/draft?model_revision=${encodeURIComponent(template.model_revision)}`);
    const draft = found.current ? found.data : null;
    if (key === wanted && survey && version === (draft && draft.version) && !unsaved.size) return { template, survey };
    let state = createState(template, submitted, draft);
    if (key === wanted && survey) state = carryOver(survey.state, state);
    key = wanted;
    version = draft && draft.version;
    survey = { template, state, draft, projectId, full: null, card: null };
    return { template, survey };
  }

  function clear() {
    key = "";
    survey = null;
    version = null;
    unsaved = new Map();
  }

  function answered(from) {
    return (questionId, scopeId, value) => {
      unsaved.set(JSON.stringify([questionId, scopeId || null]), value);
      clearTimeout(timer);
      timer = setTimeout(() => flush().catch(report), SAVE_AFTER_MS);
      const other = from === "card" ? survey.full : survey.card;
      if (other) other.redraw();
    };
  }

  /** Ghi các câu đang chờ, lần lượt từng đợt. Lỗi thì giữ lại để đợt sau ghi. */
  function flush() {
    clearTimeout(timer);
    saving = saving.catch(() => {}).then(async () => {
      if (!unsaved.size || !survey) return;
      const batch = [...unsaved].slice(0, 200);
      for (const [id] of batch) unsaved.delete(id);
      const answers = batch.map(([id, value]) => {
        const [question_id, scope_id] = JSON.parse(id);
        return { question_id, scope_id, value };
      });
      try {
        const saved = await api(`${base(survey.projectId)}/draft`, {
          method: "POST",
          json: { model_revision: survey.template.model_revision, answers },
        });
        if (saved.version) version = saved.version;
        for (const issue of saved.issues) report(new Error(issue.message));
      } catch (error) {
        for (const [id, value] of batch) if (!unsaved.has(id)) unsaved.set(id, value);
        throw error;
      }
    });
    return saving.then(() => (unsaved.size ? flush() : undefined));
  }

  async function submit(answers) {
    const { projectId, template } = survey;
    try {
      await flush();
      await api(`${base(projectId)}/submit`, {
        method: "POST",
        json: { model_revision: template.model_revision, expected_revision: template.current_revision || null, answers },
      });
    } catch (error) {
      report(error);
      return;
    }
    clear();
    await refresh();
    await onSubmitted();
  }

  function showFull() {
    if (survey.full) return;
    const { template, state, draft } = survey;
    survey.full = renderSurvey($("questionnaire-form"), template, { state, draft, onAnswer: answered("full"), onSubmit: submit });
  }

  function showCard() {
    const form = $("survey-card");
    form.hidden = !survey;
    if (!survey || survey.card) return;
    survey.card = renderSurveyCard(form, survey.template, { state: survey.state, onAnswer: answered("card"), onSubmit: submit });
  }

  return { load, clear, showFull, showCard };
}
