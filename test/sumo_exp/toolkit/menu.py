from cli import LABELS, MODES, entry


def ask(text):
    return input(text + " > ").strip().strip('"')


def main():
    for i, (name, label) in enumerate(LABELS.items(), 1):
        print(i, label)
    key = ask("選擇編號")
    if key not in [str(i) for i in range(1, len(LABELS) + 1)]:
        raise SystemExit("無效編號")
    mode = list(LABELS)[int(key) - 1]
    if mode == "compare_scenarios":
        return entry(mode, [ask("第一個結果目錄"), ask("第二個結果目錄")])
    args = ["--model", ask("SSAS 模型 ZIP 路徑")]
    if mode == "check_environment":
        return entry(mode, args)
    if mode == "replay_observed":
        if ask("開啟 GUI 重播？y/n") == "y":
            args += ["--gui", "--rate", ask("播放倍率")]
        return entry(mode, args)
    args += ["--step", ask("模擬步長（秒）")]
    if mode == "compare_observed":
        return entry(mode, args + ["--result", ask("現況結果目錄")])
    exp = mode
    if mode == "batch_run":
        for n in MODES:
            print(n, LABELS[n])
        exp = ask("輸入英文實驗名")
        args += ["--experiment", exp, "--seeds", *ask("種子，以空白分隔").split()]
    else:
        args += ["--seed", ask("隨機種子（非負整數）")]
    if exp == "vehicle_mix":
        args += ["--vehicle-type", ask("車種 ID")]
    if mode in ("batch_run", "calibrate_model"):
        args += ["--values", *ask("候選數值，以空白分隔").split()]
    else:
        if mode in MODES:
            args += ["--" + MODES[mode], ask(LABELS[mode])]
        how = ask("1 開啟 GUI，2 無畫面執行，3 只產生設定")
        if how not in ("1", "2", "3"):
            raise SystemExit("無效編號")
        args += {"1": ["--gui"], "2": [], "3": ["--prepare"]}[how]
    entry(mode, args)


if __name__ == "__main__":
    main()
