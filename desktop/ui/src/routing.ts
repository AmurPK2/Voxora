import type { Device, Route } from './api';

// Hints only. A local route is never evidence that a call is using it.
export function expectedInput(output: string): string | null {
  if (/\bcable(?:-[a-d])? input\b/i.test(output)) return output.replace(/ input\b/i, ' Output');
  if (/hitpaw virtual audio/i.test(output)) return 'Microphone (HitPaw Virtual Audio)';
  if (/sonar\s*[-–]\s*microphone|blackhole/i.test(output)) return output;
  if (/voxora[ ._-](mic|send)/i.test(output)) return 'Voxora Mic';
  return null;
}

export function isVirtual(name: string) {
  return !!expectedInput(name) || /virtual (audio|microphone)|cable(?:-[a-d])? output|voice.?meeter|loopback|monitor of |stereo mix/i.test(name);
}

export function canMonitor(name: string) {
  // Sonar groups headphone output buses and mic buses under one virtual driver.
  if (expectedInput(name)) return false;
  return !isVirtual(name) || /sonar\s*[-–]\s*(gaming|chat)\b/i.test(name);
}

export function routeProblem(devices: Device[], route: Route) {
  const lookup = (id: string | null, input: boolean) => devices.find(d => d.id === id && d.input === input);
  const source = lookup(route.input, true);
  const send = lookup(route.send, false);
  const monitor = lookup(route.monitor, false);
  if ((route.input && !source) || (route.send && !send) || (route.monitor && !monitor)) {
    return 'Selected device missing. Refresh devices and choose it again.';
  }
  if (source && isVirtual(source.name)) return 'Choose a physical microphone to avoid feedback.';
  if (send && send.id === route.monitor) return 'Choose different devices for send and headphones.';
  if (monitor && !canMonitor(monitor.name)) return 'Choose physical headphones or a Sonar Gaming or Chat output.';
  if (!send && !monitor) return 'Choose headphones to preview or a virtual cable to send.';
  return null;
}
