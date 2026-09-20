"""Short, metric-specific conflict calculation descriptions."""

from __future__ import annotations


MAX_DESCRIPTION_CHARACTERS = 150


def _checked(text: str) -> str:
    if not text or len(text) > MAX_DESCRIPTION_CHARACTERS:
        raise ValueError(
            f"metric calculation description must contain 1-{MAX_DESCRIPTION_CHARACTERS} characters"
        )
    return text


def format_video_time(time_seconds: float) -> str:
    milliseconds = max(0, round(float(time_seconds) * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def ttc_description(sample: dict) -> str:
    time_text = format_video_time(sample["observation_time_seconds"])
    resolution = sample.get("ttc_resolution_seconds") or sample.get(
        "frame_interval_seconds"
    )
    if resolution is not None and (
        sample.get("ttc_interval_censored")
        or float(sample["ttc_seconds"]) < float(resolution)
    ):
        return _checked(
            f"TTC：影片時間{time_text}，V{int(sample['vehicle_1_id'])}與"
            f"V{int(sample['vehicle_2_id'])}的OBB預測在一個觀測間隔內接觸；"
            f"計算值低於本片每幀{float(resolution):.3f}秒，不顯示毫秒級假精度，實際碰撞須由影片複核。"
        )
    return _checked(
        f"TTC：影片時間{time_text}，假設V{int(sample['vehicle_1_id'])}與"
        f"V{int(sample['vehicle_2_id'])}維持當下速度沿各自實測路徑前進，"
        f"兩個OBB車身預計{float(sample['ttc_seconds']):.3f}秒後首次接觸於"
        f"({float(sample['predicted_collision_x_m']):.2f},"
        f"{float(sample['predicted_collision_y_m']):.2f})m；這是事件最低TTC。"
    )


def ttc_calculation_inputs(sample: dict) -> dict:
    return {
        "method": "fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5",
        "frame_number": sample["frame_number"],
        "observation_time_seconds": sample["observation_time_seconds"],
        "ttc_seconds": sample["ttc_seconds"],
        "solver_ttc_seconds": sample.get("solver_ttc_seconds"),
        "ttc_resolution_seconds": sample.get("ttc_resolution_seconds"),
        "ttc_interval_censored": sample.get("ttc_interval_censored", False),
        "predicted_collision_time_seconds": sample["predicted_collision_time_seconds"],
        "predicted_collision_position_m": [
            sample["predicted_collision_x_m"], sample["predicted_collision_y_m"]
        ],
        "prediction_model": "current-speed-along-path-bounded-yaw-v2",
        "body_model": "oriented-bounding-rectangle-v1",
        "vehicles": [
            {
                "vehicle_id": sample[f"vehicle_{index}_id"],
                "class_id": sample[f"vehicle_{index}_class_id"],
                "length_m": sample[f"vehicle_{index}_length_m"],
                "width_m": sample[f"vehicle_{index}_width_m"],
                "speed_mps": sample[f"vehicle_{index}_speed_mps"],
                "heading_rad": sample[f"vehicle_{index}_heading_rad"],
            }
            for index in (1, 2)
        ],
    }


def pet_description(result: dict) -> str:
    applicability = result["applicability"]
    if applicability == "overlapping_occupancy":
        return _checked(
            f"PET：V{int(result['encroaching_vehicle_id'])}與"
            f"V{int(result['subsequent_vehicle_id'])}在TTC預測參考位置的物理時間軌跡重建中，"
            "兩個vehicle-center OBB占用時段重疊；PET為0秒，是否實際接觸仍須影片QA。"
        )
    if applicability == "computed":
        if result.get("pet_interval_censored"):
            return _checked(
                f"PET：V{int(result['encroaching_vehicle_id'])}離開TTC預測參考位置後，"
                f"V{int(result['subsequent_vehicle_id'])}進入；原始間隔小於本片每幀"
                f"{float(result['pet_resolution_seconds']):.3f}秒，正式結果以區間表示，不宣稱毫秒精度。"
            )
        departure_text = format_video_time(result["encroaching_departure_time_seconds"])
        arrival_text = format_video_time(result["subsequent_arrival_time_seconds"])
        return _checked(
            f"PET：在TTC預測參考位置，V{int(result['encroaching_vehicle_id'])}的重建OBB於"
            f"{departure_text}完全離開後，V{int(result['subsequent_vehicle_id'])}於"
            f"{arrival_text}進入同一位置；物理時間軌跡的占用間隔為"
            f"{float(result['pet_seconds']):.3f}秒。"
        )
    return _checked(
        "PET：逐一檢查本事件所有TTC預測參考位置，物理時間軌跡未重建出兩車OBB共同占用同一位置；PET不適用且為NULL，與觀測Conflict Point效度無關。"
    )


def ppet_description(result: dict) -> str:
    applicability = result["applicability"]
    if applicability == "predicted_occupancy_overlap":
        time_text = format_video_time(result["minimum_ppet_time_seconds"])
        return _checked(
            f"PPET：物理時間{time_text}，V{int(result['minimum_predicted_first_vehicle_id'])}與"
            f"V{int(result['minimum_predicted_subsequent_vehicle_id'])}維持當下速度沿實測路徑及限制轉向投影至PET參考位置；"
            "模型OBB占用時段重疊，最低PPET為0秒，是否實際接觸仍須影片QA。"
        )
    if applicability == "computed":
        time_text = format_video_time(result["minimum_ppet_time_seconds"])
        if result.get("ppet_interval_censored"):
            return _checked(
                f"PPET：物理時間{time_text}，兩車維持當下速度沿實測路徑及限制轉向投影至PET參考位置；"
                f"原始最低間隔小於本片每幀{float(result['ppet_resolution_seconds']):.3f}秒，"
                "正式結果以區間表示，不宣稱毫秒精度。"
            )
        clearance_text = format_video_time(
            result["minimum_first_predicted_clearance_time_seconds"]
        )
        arrival_text = format_video_time(
            result["minimum_subsequent_predicted_arrival_time_seconds"]
        )
        return _checked(
            f"PPET：物理時間{time_text}，兩車維持當下速度沿實測路徑及限制轉向投影至PET參考位置；"
            f"V{int(result['minimum_predicted_first_vehicle_id'])}預計{clearance_text}離開，"
            f"V{int(result['minimum_predicted_subsequent_vehicle_id'])}預計{arrival_text}進入，"
            f"相隔{float(result['minimum_ppet_seconds']):.3f}秒，為事件最低PPET。"
        )
    if applicability == "geometry_invalid":
        return _checked(
            "PPET：來源PET未建立可用的TTC預測參考位置共同OBB占用，因此無預測種子，結果為NULL；這與觀測Conflict Point效度無關。"
        )
    return _checked(
        "PPET：事件前3秒的物理時間窗內缺少完整雙車速度或可用未來路徑，無法建立兩車到達PET參考位置的預測，結果為NULL。"
    )


def drac_description(result: dict) -> str:
    time_text = format_video_time(result["maximum_time_seconds"])
    applicability = result["applicability"]
    if applicability == "computed":
        if result.get("source_ttc_interval_censored"):
            ttc_text = (
                f"原TTC落在小於{float(result['source_ttc_resolution_seconds']):.3f}秒的觀測區間"
            )
        else:
            ttc_text = f"原預測{float(result['source_ttc_seconds']):.3f}秒後兩車OBB重疊"
        return _checked(
            f"DRAC：物理時間{time_text}，{ttc_text}；"
            f"V{int(result['reacting_vehicle_id'])}以{float(result['reacting_speed_mps']):.3f} m/s行駛，"
            f"若立即採{float(result['maximum_drac_mps2']):.3f} m/s²等減速，可消除預測重疊，為事件最大值。"
        )
    if applicability == "no_deceleration_required":
        return _checked(
            f"DRAC：物理時間{time_text}，依兩車當時速度、實測路徑與OBB重新檢查，未形成未來車身重疊，"
            "不需要減速即可避免碰撞，因此DRAC為0 m/s²。"
        )
    return _checked(
        f"DRAC：物理時間{time_text}，兩車當前OBB已重疊，或任一車單獨立即減速仍無法消除預測重疊；"
        "缺乏可成立的避免碰撞減速度，因此DRAC為NULL。"
    )


def sgap_description(result: dict) -> str:
    if result["minimum_sgap_m"] is None:
        if result.get("applicability") == "not_applicable_observed_obb_overlap":
            return _checked(
                "SGAP：事件內vehicle-center OBB出現觀測重疊，無法把模型重疊當成實際0 m車距；整個事件標記不適用並保留QA旗標。"
            )
        return _checked(
            "SGAP：事件期間未形成可由影片幾何確認的同向前後車關係；SGAP僅定義領先車車尾至跟隨車車頭的縱向淨距，因此結果為NULL。"
        )
    time_text = format_video_time(result["minimum_time_seconds"])
    selected = (result.get("calculation_inputs") or {}).get("selected_sample") or {}
    follower_id = int(selected["follower_vehicle_id"])
    leader_id = int(selected["leader_vehicle_id"])
    if result.get("sgap_interval_censored"):
        return _checked(
            f"SGAP：物理時間{time_text}，依vehicle center與OBB計算；"
            f"V{leader_id}車尾至V{follower_id}車頭的原始距離低於空間解析度，"
            f"正式結果為< {float(result['sgap_resolution_m']):.3f} m。"
        )
    if float(result["minimum_sgap_m"]) == 0:
        return _checked(
            f"SGAP：物理時間{time_text}，依當下vehicle center、方向及車種長寬建立OBB；"
            f"跟隨車V{follower_id}車頭已到達領先車V{leader_id}車尾，事件最小縱向淨距為0 m，0為有效值。"
        )
    return _checked(
        f"SGAP：物理時間{time_text}，依當下vehicle center、方向及車種長寬建立OBB；"
        f"領先車V{leader_id}車尾至跟隨車V{follower_id}車頭的縱向淨距為"
        f"{float(result['minimum_sgap_m']):.3f} m，為事件最小值。"
    )


def tgap_description(result: dict) -> str:
    if result["minimum_tgap_seconds"] is None:
        if result["applicability"] == "follower_not_moving":
            return _checked(
                "TGAP：事件雖有同向前後車SGAP，但所有適用時刻的跟隨車均未行駛；距離無法除以有效速度，因此結果為NULL，不代表0秒。"
            )
        if result["applicability"] == "missing_follower_speed":
            return _checked(
                "TGAP：事件雖有同向前後車SGAP，但缺少同一物理時刻的跟隨車速度；無法換算時間間距，因此結果為NULL。"
            )
        if result["applicability"] == "source_sgap_not_applicable_observed_obb_overlap":
            return _checked(
                "TGAP：來源SGAP事件因模型OBB重疊列為不適用，不能以零距離換算TGAP；結果為NULL，此QA狀態不代表影片中實際碰撞。"
            )
        return _checked(
            "TGAP：事件期間沒有可成立的同向前後車SGAP，無法以跟隨車當下速度換算時間間距，因此結果為NULL。"
        )
    time_text = format_video_time(result["minimum_time_seconds"])
    if float(result["minimum_tgap_seconds"]) == 0:
        return _checked(
            f"TGAP：物理時間{time_text}，領先車V{int(result['leader_vehicle_id'])}與跟隨車"
            f"V{int(result['follower_vehicle_id'])}的SGAP為0 m；跟隨車速度為"
            f"{float(result['follower_speed_mps']):.3f} m/s，故事件最小TGAP為0秒，0為有效值。"
        )
    return _checked(
        f"TGAP：物理時間{time_text}，領先車V{int(result['leader_vehicle_id'])}與跟隨車"
        f"V{int(result['follower_vehicle_id'])}的SGAP為{float(result['source_sgap_m']):.3f} m；"
        f"除以跟隨車速度{float(result['follower_speed_mps']):.3f} m/s，得事件最小TGAP "
        f"{float(result['minimum_tgap_seconds']):.3f}秒。"
    )


def br_description(result: dict) -> str:
    if result["maximum_br_mps2"] is None:
        return _checked(
            "BR：事件期間兩車均缺少連續前後時間點的有效實體速度，無法依物理時間計算中央差分，因此結果為NULL，不代表沒有煞車。"
        )
    time_text = format_video_time(result["maximum_time_seconds"])
    if float(result["maximum_br_mps2"]) == 0:
        return _checked(
            f"BR：物理時間{time_text}，事件期間兩車全部可用實體速度中央差分皆為0或加速，未觀察到減速；"
            "事件最大BR為0 m/s²，0為有效值。"
        )
    return _checked(
        f"BR：物理時間{time_text}，V{int(result['braking_vehicle_id'])}在"
        f"{format_video_time(result['previous_time_seconds'])}至{format_video_time(result['following_time_seconds'])}"
        f"實體速度由{float(result['previous_speed_mps']):.3f}降至{float(result['following_speed_mps']):.3f} m/s；"
        f"中央差分加速度{float(result['central_acceleration_mps2']):.3f} m/s²，事件最大BR為"
        f"{float(result['maximum_br_mps2']):.3f} m/s²。"
    )


def mdrac_description(result: dict) -> str:
    time_text = format_video_time(result["maximum_time_seconds"])
    applicability = result["applicability"]
    if result.get("source_ttc_interval_censored"):
        ttc_text = (
            f"原TTC落在小於{float(result['source_ttc_resolution_seconds']):.3f}秒的觀測區間"
        )
    else:
        ttc_text = f"原預測{float(result.get('source_ttc_seconds') or 0):.3f}秒後OBB重疊"
    if applicability == "computed_finite_maximum":
        suffix = ""
        if int(result.get("undefined_sample_count") or 0):
            suffix = f"；另有{int(result['undefined_sample_count'])}個時刻在反應完成前預測重疊"
        return _checked(
            f"MDRAC：物理時間{time_text}，{ttc_text}；"
            f"V{int(result['reacting_vehicle_id'])}先以{float(result['reacting_speed_mps']):.3f} m/s維持反應1.000秒，"
            f"再以{float(result['maximum_mdrac_mps2']):.3f} m/s²等減速可消除重疊，為事件最大有限值{suffix}。"
        )
    if applicability == "no_deceleration_required":
        return _checked(
            f"MDRAC：物理時間{time_text}，納入1.000秒反應時間後重新檢查，原運動未形成未來OBB重疊，"
            "不需減速即可避免碰撞，因此MDRAC為0 m/s²。"
        )
    if applicability == "collision_before_reaction_complete":
        return _checked(
            f"MDRAC：物理時間{time_text}，{ttc_text}，短於1.000秒反應時間；"
            "駕駛尚未開始減速即預測重疊，沒有有限MDRAC，結果為NULL。"
        )
    if applicability == "source_immediate_drac_unavailable":
        return _checked(
            f"MDRAC：物理時間{time_text}，同時刻立即反應DRAC已無可行單車減速解；"
            "延遲1.000秒不建立更有利的有限解，因此MDRAC為NULL。"
        )
    return _checked(
        f"MDRAC：物理時間{time_text}，等待1.000秒反應後，任一車單獨採固定減速度仍無法消除預測OBB重疊；"
        "沒有可成立的有限MDRAC，結果為NULL。"
    )
