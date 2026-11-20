export function timeStatusLabel(time) {
  return ({ recognizing_time: "辨識時間中", input_required: "待輸入物理時間", time_confirmed: "時間已確認", failed: "時間處理失敗", time_recognition_failed: "時間辨識未通過" })[time?.status] || "";
}

export function needsUploadPolling(receipt) {
  return ["validating", "recognizing_time"].includes(receipt.status)
    || (receipt.status === "time_confirmed" && receipt.analysis?.status === "waiting");
}

// Convert an explicitly entered wall clock in the server-provided IANA zone.
// Never use the browser zone. Reject DST gaps and ambiguous repeated clocks.
export function zonedInputToIso(input, timeZone) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$/.exec(input);
  if (!match || !timeZone) throw new Error("請輸入完整日期時間，並確認地點時區。");
  const [, y, mo, d, h, mi, s = "0", ms = "0"] = match;
  const target = Date.UTC(+y, +mo - 1, +d, +h, +mi, +s, +(ms.padEnd(3, "0")));
  if (new Date(target).toISOString().slice(0, 16) !== input.slice(0, 16)) throw new Error("日期時間無效。");
  const formatter = new Intl.DateTimeFormat("en-GB", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const wall = (stamp) => {
    const p = Object.fromEntries(formatter.formatToParts(stamp).map(({ type, value }) => [type, value]));
    return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second);
  };
  const offsets = new Set([-36, 0, 36].map((hours) => {
    const stamp = Math.floor((target + hours * 3600000) / 1000) * 1000;
    return wall(stamp) - stamp;
  }));
  const matches = [...offsets].map((offset) => target - offset)
    .filter((stamp) => wall(stamp) === Math.floor(target / 1000) * 1000);
  if (matches.length !== 1) throw new Error("此時間位於時區的夏令時間切換缺口或重複區間，請核對影格時間。");
  return new Date(matches[0]).toISOString();
}
