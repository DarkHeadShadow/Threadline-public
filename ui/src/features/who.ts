/** Whose timeline: one person, several together (the shared timeline), or one conversation (a group chat). */
export type Who = number | number[] | { conversation: number };
export const isConversation = (who: Who): who is { conversation: number } => typeof who === 'object' && !Array.isArray(who);
export const whoParams = (who: Who): { person_ids?: string[]; person_id?: number; conversation_id?: number } => (
  isConversation(who) ? { conversation_id: who.conversation } : Array.isArray(who) ? { person_ids: who.map(String) } : { person_id: who });
