// A stand-in agent whose turn never finishes on its own: it reports progress and then waits.
import readline from 'node:readline';

const emit = (event) => process.stdout.write(`${JSON.stringify(event)}\n`);

readline.createInterface({input: process.stdin}).on('line', (line) => {
  if (!line.trim()) return;
  const turnId = 'turn-slow';
  emit({type: 'turn', turn_id: turnId});
  emit({type: 'tool_start', turn_id: turnId, tool: {id: 'tool-1', name: 'aimax_narrative_planning'}});
  emit({type: 'tool_progress', turn_id: turnId, tool: {name: 'aimax_narrative_planning'}, progress: {stage: 'design_storyboard', message: 'Designing storyboard'}});
  emit({type: 'token', turn_id: turnId, delta: 'Work'});
  emit({type: 'token', turn_id: turnId, delta: 'ing…'});
});
