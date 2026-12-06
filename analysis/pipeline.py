from __future__ import annotations

import json
import os
import time
from typing import Any

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go


PROJECT_META = {
    'topic_id': 'REN-01',
    'pillar': 'Renewable Energy Systems (Pillar 4)',
    'concept': 'Power Curve Deviation',
    'project_title': 'Wind Turbine Power Curve Deviation & Telemetry Analytics Dashboard',
    'researcher_name': 'Gerald Angelo Q. Cabiles',
    'student_id': 'TUPM-26-1094',
    'github_handle': 'Cyberssaain',
    'unique_filter': "turbine_id == 'T01' and wind_speed_ms >= 3.0",
    'group_column': 'operating_regime',
    'groups': ['Moderate Wind (3.0–8.5 m/s)', 'High Wind (> 8.5 m/s)'],
    'ddof': 1,
    'variance_basis': 'Sample variance and sample standard deviation (ddof = 1)',
}

REQUIRED_COLUMNS = [
    'timestamp',
    'turbine_id',
    'wind_speed_ms',
    'active_power_kw',
    'reference_power_kw',
]


class PipelineError(Exception):
    """Raised when a deterministic validation or data-sufficiency rule fails."""


def ensure_sample_dataset(raw_csv_path: str) -> str:
    """Creates a realistic sample SCADA dataset if no CSV exists yet for initial testing."""
    os.makedirs(os.path.dirname(raw_csv_path), exist_ok=True)
    if os.path.exists(raw_csv_path):
        return raw_csv_path

    rng = np.random.default_rng(261094)
    n_rows = 240
    timestamps = pd.date_range('2026-10-01 00:00:00', periods=n_rows, freq='1h')
    turbines = np.where(np.arange(n_rows) % 3 == 0, 'T02', 'T01')
    wind_speed = np.clip(rng.normal(loc=8.2, scale=2.8, size=n_rows), 1.5, 16.5)

    # Theoretical reference power curve (capped around rated output 2000 kW above ~12 m/s)
    ref_power = np.where(
        wind_speed < 3.0,
        0.0,
        np.clip(1.85 * (wind_speed ** 3), 0.0, 2000.0),
    )

    # Measured power with natural telemetry noise + occasional deviation / curtailment events
    noise = rng.normal(loc=-35.0, scale=110.0, size=n_rows)
    active_power = np.clip(ref_power + noise, 0.0, 2150.0)

    # Inject a few realistic anomalies, missing entries, and a duplicate row
    active_power[18] = ref_power[18] - 620.0
    active_power[64] = ref_power[64] - 580.0
    active_power[112] = np.nan
    wind_speed[47] = np.nan

    df = pd.DataFrame({
        'timestamp': timestamps.strftime('%Y-%m-%d %H:%M:%S'),
        'turbine_id': turbines,
        'wind_speed_ms': np.round(wind_speed, 2),
        'active_power_kw': np.round(active_power, 2),
        'reference_power_kw': np.round(ref_power, 2),
    })

    # Append one exact duplicate row to demonstrate Stage 4 deduplication
    df = pd.concat([df, df.iloc[[5]]], ignore_index=True)
    df.to_csv(raw_csv_path, index=False)
    return raw_csv_path


def load_and_verify_dataset(csv_path: str) -> pd.DataFrame:
    """Stage 1: Load CSV dataset and verify required columns exist."""
    if not os.path.exists(csv_path):
        raise PipelineError(f"Dataset file not found at '{csv_path}'.")

    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise PipelineError(f"Failed to read CSV dataset: {exc}") from exc

    if df.empty:
        raise PipelineError("Dataset is empty; no observations available.")

    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        raise PipelineError(f"Missing required columns: {', '.join(missing_cols)}")

    return df.copy()


def standardize_records(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Stage 2: Convert numeric/date fields, normalize units, and track conversion issues."""
    work = df.copy()
    raw_numeric_na = {}
    for col in ['wind_speed_ms', 'active_power_kw', 'reference_power_kw']:
        before_na = int(work[col].isna().sum())
        work[col] = pd.to_numeric(work[col], errors='coerce')
        after_na = int(work[col].isna().sum())
        raw_numeric_na[col] = after_na - before_na

    work['timestamp_parsed'] = pd.to_datetime(work['timestamp'], errors='coerce')
    bad_timestamps = int(work['timestamp_parsed'].isna().sum())
    work['turbine_id'] = work['turbine_id'].astype(str).str.strip().str.upper()

    conversion_log = {
        'coerced_non_numeric_counts': raw_numeric_na,
        'invalid_timestamp_count': bad_timestamps,
    }
    return work, conversion_log


def filter_turbine_subset(df: pd.DataFrame) -> pd.DataFrame:
    """Stage 3: Apply unique filter for REN-01 (Turbine T01 at cut-in wind speed >= 3.0 m/s)."""
    mask = (df['turbine_id'] == 'T01') & (df['wind_speed_ms'] >= 3.0)
    subset = df.loc[mask].copy()
    if subset.empty:
        raise PipelineError("Unique filter returned 0 rows. Check turbine_id 'T01' and wind_speed_ms >= 3.0.")
    return subset


def clean_telemetry_data(subset_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Stage 4: Deduplicate, handle missing values, compute deviation, and flag outliers via IQR."""
    before_dedup = len(subset_df)
    dedup_df = subset_df.drop_duplicates(subset=['timestamp', 'turbine_id', 'wind_speed_ms', 'active_power_kw']).copy()
    duplicates_removed = before_dedup - len(dedup_df)

    missing_before = int(dedup_df[['timestamp_parsed', 'wind_speed_ms', 'active_power_kw', 'reference_power_kw']].isna().sum().sum())
    cleaned = dedup_df.dropna(subset=['timestamp_parsed', 'wind_speed_ms', 'active_power_kw', 'reference_power_kw']).copy()
    rows_dropped_missing = len(dedup_df) - len(cleaned)

    if len(cleaned) < 10:
        raise PipelineError(f"Insufficient valid observations after cleaning ({len(cleaned)} rows; at least 10 required).")

    cleaned = cleaned.sort_values('timestamp_parsed').reset_index(drop=True)
    cleaned['power_deviation_kw'] = cleaned['active_power_kw'] - cleaned['reference_power_kw']
    cleaned['operating_regime'] = np.where(
        cleaned['wind_speed_ms'] <= 8.5,
        'Moderate Wind (3.0–8.5 m/s)',
        'High Wind (> 8.5 m/s)',
    )

    # Reproducible IQR outlier flagging on power_deviation_kw (retained for inspection, flagged clearly)
    dev_arr = cleaned['power_deviation_kw'].to_numpy(dtype=float)
    q1, q3 = np.percentile(dev_arr, [25, 75])
    iqr = float(q3 - q1)
    lower_fence = float(q1 - 1.5 * iqr)
    upper_fence = float(q3 + 1.5 * iqr)
    cleaned['is_outlier_iqr'] = (dev_arr < lower_fence) | (dev_arr > upper_fence)
    flagged_count = int(cleaned['is_outlier_iqr'].sum())

    cleaning_summary = {
        'subset_rows_before_dedup': before_dedup,
        'duplicates_removed': duplicates_removed,
        'missing_cells_detected_in_subset': missing_before,
        'rows_removed_for_missing': rows_dropped_missing,
        'final_cleaned_rows': len(cleaned),
        'iqr_q1_kw': round(float(q1), 4),
        'iqr_q3_kw': round(float(q3), 4),
        'iqr_value_kw': round(iqr, 4),
        'iqr_lower_fence_kw': round(lower_fence, 4),
        'iqr_upper_fence_kw': round(upper_fence, 4),
        'flagged_outliers_count': flagged_count,
    }
    return cleaned, cleaning_summary


def _variable_metrics(series: np.ndarray, ddof: int = 1) -> dict[str, Any]:
    n = int(series.size)
    mean_val = float(np.mean(series))
    median_val = float(np.median(series))
    var_val = float(np.var(series, ddof=ddof))
    std_val = float(np.std(series, ddof=ddof))
    q1, q3 = np.percentile(series, [25, 75])
    iqr_val = float(q3 - q1)
    val_range = float(np.max(series) - np.min(series))

    if std_val == 0 or n < 3:
        skew_val = 0.0
    else:
        centered = series - mean_val
        skew_val = float((np.mean(centered ** 3)) / (std_val ** 3))

    return {
        'count': n,
        'mean': round(mean_val, 4),
        'median': round(median_val, 4),
        'std': round(std_val, 4),
        'variance': round(var_val, 4),
        'iqr': round(iqr_val, 4),
        'range': round(val_range, 4),
        'skewness': round(skew_val, 4),
    }


def compute_statistics(cleaned_df: pd.DataFrame, ddof: int = 1) -> dict[str, Any]:
    """Stage 5: Compute NumPy descriptive stats, distribution metrics, correlation, and group comparison."""
    wind = cleaned_df['wind_speed_ms'].to_numpy(dtype=float)
    power = cleaned_df['active_power_kw'].to_numpy(dtype=float)
    dev = cleaned_df['power_deviation_kw'].to_numpy(dtype=float)

    wind_stats = _variable_metrics(wind, ddof=ddof)
    power_stats = _variable_metrics(power, ddof=ddof)
    dev_stats = _variable_metrics(dev, ddof=ddof)

    # Pearson correlation between wind speed and active power
    if np.std(wind, ddof=ddof) == 0 or np.std(power, ddof=ddof) == 0:
        pearson_r = None
        corr_note = "Pearson correlation omitted because one variable has zero variance."
    else:
        pearson_r = round(float(np.corrcoef(wind, power)[0, 1]), 4)
        corr_note = (
            "Measures linear association between wind speed (m/s) and active power (kW); "
            "note that standard wind turbine power curves follow a nonlinear cubic/capped profile."
        )

    group_rows = []
    for label, grp in cleaned_df.groupby('operating_regime', sort=False):
        g_wind = grp['wind_speed_ms'].to_numpy(dtype=float)
        g_power = grp['active_power_kw'].to_numpy(dtype=float)
        g_dev = grp['power_deviation_kw'].to_numpy(dtype=float)
        group_rows.append({
            'group_label': label,
            'n': int(len(grp)),
            'mean_wind_ms': round(float(np.mean(g_wind)), 3),
            'mean_power_kw': round(float(np.mean(g_power)), 2),
            'median_deviation_kw': round(float(np.median(g_dev)), 2),
            'std_deviation_kw': round(float(np.std(g_dev, ddof=ddof)), 2),
            'var_deviation_kw2': round(float(np.var(g_dev, ddof=ddof)), 2),
        })

    interpretations = {
        'descriptive': (
            f"Across n = {power_stats['count']} cleaned T01 intervals (>= 3.0 m/s), mean active power is "
            f"{power_stats['mean']} kW (median {power_stats['median']} kW, sample SD {power_stats['std']} kW, "
            f"sample variance {power_stats['variance']} kW^2, ddof={ddof})."
        ),
        'distribution': (
            f"Power deviation has skewness {dev_stats['skewness']} and IQR {dev_stats['iqr']} kW "
            f"(range {dev_stats['range']} kW), indicating whether occasional negative excursions pull the mean."
        ),
        'outliers': (
            "IQR fencing (Q1 - 1.5*IQR to Q3 + 1.5*IQR) flags unusual power deviations as statistical "
            "candidates for curtailment, high turbulence, or sensor anomalies—not automatic hardware faults."
        ),
        'correlation': corr_note,
        'groups': (
            "Comparing Moderate Wind (3.0–8.5 m/s) against High Wind (> 8.5 m/s) shows how output and "
            "deviation spread shift as the turbine approaches or reaches rated power behavior."
        ),
    }

    return {
        'ddof': ddof,
        'wind_speed_ms': wind_stats,
        'active_power_kw': power_stats,
        'power_deviation_kw': dev_stats,
        'pearson_r_wind_power': pearson_r,
        'group_comparison': group_rows,
        'interpretations': interpretations,
    }


def generate_visualizations(
    cleaned_df: pd.DataFrame,
    static_dir: str,
    anim_dir: str,
) -> dict[str, str]:
    """Stage 6: Generate 3 distinct static graphs (PNG) and 2 playable Plotly HTML animations."""
    os.makedirs(static_dir, exist_ok=True)
    os.makedirs(anim_dir, exist_ok=True)

    plt.style.use('seaborn-v0_8-whitegrid')

    # 1. Static Graph 1: Wind Speed vs. Active Power Scatter Plot
    fig1_path = os.path.join(static_dir, 'ren01_power_curve_scatter.png')
    fig, ax = plt.subplots(figsize=(7.2, 4.4), dpi=150)
    for regime, grp in cleaned_df.groupby('operating_regime', sort=False):
        ax.scatter(
            grp['wind_speed_ms'],
            grp['active_power_kw'],
            label=f"{regime} (n={len(grp)})",
            alpha=0.78,
            s=28,
        )
    ax.plot(
        cleaned_df.sort_values('wind_speed_ms')['wind_speed_ms'],
        cleaned_df.sort_values('wind_speed_ms')['reference_power_kw'],
        color='#111827',
        linestyle='--',
        linewidth=1.5,
        label='Reference Curve (kW)',
    )
    ax.set_title('REN-01: Measured Active Power vs. Wind Speed (Turbine T01)')
    ax.set_xlabel('Wind Speed (m/s)')
    ax.set_ylabel('Active Power (kW)')
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(fig1_path)
    plt.close(fig)

    # 2. Static Graph 2: Power Deviation Boxplot by Operating Regime
    fig2_path = os.path.join(static_dir, 'ren01_deviation_boxplot.png')
    fig, ax = plt.subplots(figsize=(7.2, 4.4), dpi=150)
    groups = list(cleaned_df.groupby('operating_regime', sort=False))
    data_lists = [g[1]['power_deviation_kw'].to_numpy(dtype=float) for g in groups]
    labels = [g[0] for g in groups]
    ax.boxplot(data_lists, tick_labels=labels, patch_artist=True)
    ax.axhline(0, color='#6b7280', linestyle=':', linewidth=1.1, label='Zero Deviation Baseline')
    ax.set_title('REN-01: Power Deviation Distribution Across Operating Regimes')
    ax.set_xlabel('Operating Regime')
    ax.set_ylabel('Power Deviation: Active - Reference (kW)')
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(fig2_path)
    plt.close(fig)

    # 3. Static Graph 3: Histogram of Power Deviation with IQR Fences
    fig3_path = os.path.join(static_dir, 'ren01_deviation_histogram.png')
    fig, ax = plt.subplots(figsize=(7.2, 4.4), dpi=150)
    dev_vals = cleaned_df['power_deviation_kw'].to_numpy(dtype=float)
    q1, q3 = np.percentile(dev_vals, [25, 75])
    iqr = q3 - q1
    ax.hist(dev_vals, bins=22, color='#0f766e', alpha=0.82, edgecolor='white')
    ax.axvline(q1 - 1.5 * iqr, color='#dc2626', linestyle='--', linewidth=1.2, label='IQR Lower Fence')
    ax.axvline(q3 + 1.5 * iqr, color='#dc2626', linestyle='--', linewidth=1.2, label='IQR Upper Fence')
    ax.set_title('REN-01: Distribution of Power Deviations & IQR Outlier Fences')
    ax.set_xlabel('Power Deviation (kW)')
    ax.set_ylabel('Observation Count')
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(fig3_path)
    plt.close(fig)

    # 4. Playable Animation 1 (Plotly HTML): Chronological Active vs. Reference Power Over Time
    anim1_path = os.path.join(anim_dir, 'ren01_anim_timeseries.html')
    step = max(1, len(cleaned_df) // 24)
    indices = list(range(step, len(cleaned_df) + 1, step))
    if indices[-1] != len(cleaned_df):
        indices.append(len(cleaned_df))

    frames_1 = []
    for idx in indices:
        chunk = cleaned_df.iloc[:idx]
        frames_1.append(go.Frame(
            name=str(idx),
            data=[
                go.Scatter(
                    x=chunk['timestamp_parsed'],
                    y=chunk['active_power_kw'],
                    mode='lines+markers',
                    name='Active Power (kW)',
                ),
                go.Scatter(
                    x=chunk['timestamp_parsed'],
                    y=chunk['reference_power_kw'],
                    mode='lines',
                    name='Reference Power (kW)',
                ),
            ],
        ))

    init_chunk = cleaned_df.iloc[:indices[0]]
    fig_anim1 = go.Figure(
        data=[
            go.Scatter(
                x=init_chunk['timestamp_parsed'],
                y=init_chunk['active_power_kw'],
                mode='lines+markers',
                name='Active Power (kW)',
            ),
            go.Scatter(
                x=init_chunk['timestamp_parsed'],
                y=init_chunk['reference_power_kw'],
                mode='lines',
                name='Reference Power (kW)',
            ),
        ],
        frames=frames_1,
    )
    fig_anim1.update_layout(
        title='Animation 1: Cumulative Chronological Power Trajectory (Timestamp Progression)',
        xaxis_title='Timestamp (UTC/Local Log Time)',
        yaxis_title='Power (kW)',
        yaxis=dict(range=[0, max(2250, float(cleaned_df['active_power_kw'].max()) * 1.1)]),
        updatemenus=[{
            'type': 'buttons',
            'showactive': False,
            'buttons': [
                {'label': 'Play', 'method': 'animate', 'args': [None, {'frame': {'duration': 250, 'redraw': True}, 'fromcurrent': True}]},
                {'label': 'Pause', 'method': 'animate', 'args': [[None], {'frame': {'duration': 0, 'redraw': False}, 'mode': 'immediate'}]},
            ],
        }],
    )
    fig_anim1.write_html(anim1_path, full_html=True, include_plotlyjs='cdn')

    # 5. Playable Animation 2 (Plotly HTML): Rolling Window Wind Speed vs. Power Deviation
    anim2_path = os.path.join(anim_dir, 'ren01_anim_rolling_deviation.html')
    win_size = min(15, max(5, len(cleaned_df) // 6))
    frames_2 = []
    frame_starts = list(range(0, len(cleaned_df) - win_size + 1, max(1, (len(cleaned_df) - win_size) // 20)))

    for start in frame_starts:
        window = cleaned_df.iloc[start:start + win_size]
        frames_2.append(go.Frame(
            name=str(start),
            data=[
                go.Scatter(
                    x=window['wind_speed_ms'],
                    y=window['power_deviation_kw'],
                    mode='markers',
                    marker=dict(size=9, color=np.where(window['is_outlier_iqr'], '#dc2626', '#0284c7')),
                    name='Window Observations',
                )
            ],
        ))

    first_win = cleaned_df.iloc[0:win_size]
    fig_anim2 = go.Figure(
        data=[
            go.Scatter(
                x=first_win['wind_speed_ms'],
                y=first_win['power_deviation_kw'],
                mode='markers',
                marker=dict(size=9, color=np.where(first_win['is_outlier_iqr'], '#dc2626', '#0284c7')),
                name='Window Observations',
            )
        ],
        frames=frames_2,
    )
    fig_anim2.update_layout(
        title=f'Animation 2: Sliding {win_size}-Observation Window of Power Deviation vs. Wind Speed',
        xaxis_title='Wind Speed (m/s)',
        yaxis_title='Power Deviation (kW)',
        xaxis=dict(range=[2.5, max(17.0, float(cleaned_df['wind_speed_ms'].max()) + 1.0)]),
        yaxis=dict(range=[float(cleaned_df['power_deviation_kw'].min()) - 100, float(cleaned_df['power_deviation_kw'].max()) + 100]),
        updatemenus=[{
            'type': 'buttons',
            'showactive': False,
            'buttons': [
                {'label': 'Play', 'method': 'animate', 'args': [None, {'frame': {'duration': 300, 'redraw': True}, 'fromcurrent': True}]},
                {'label': 'Pause', 'method': 'animate', 'args': [[None], {'frame': {'duration': 0, 'redraw': False}, 'mode': 'immediate'}]},
            ],
        }],
    )
    fig_anim2.write_html(anim2_path, full_html=True, include_plotlyjs='cdn')

    return {
        'scatter_png': os.path.basename(fig1_path),
        'boxplot_png': os.path.basename(fig2_path),
        'histogram_png': os.path.basename(fig3_path),
        'anim_timeseries_html': os.path.basename(anim1_path),
        'anim_rolling_html': os.path.basename(anim2_path),
    }


def export_pipeline_artifacts(
    cleaned_df: pd.DataFrame,
    cleaning_summary: dict[str, Any],
    stats: dict[str, Any],
    viz_files: dict[str, str],
    tables_dir: str,
    elapsed_ms: float,
) -> dict[str, str]:
    """Stage 8: Save cleaned CSV data and JSON/CSV summary tables for reproducibility."""
    os.makedirs(tables_dir, exist_ok=True)

    cleaned_csv_path = os.path.join(tables_dir, 'ren01_cleaned_subset.csv')
    summary_json_path = os.path.join(tables_dir, 'ren01_pipeline_summary.json')
    groups_csv_path = os.path.join(tables_dir, 'ren01_group_comparison.csv')

    export_cols = [
        'timestamp', 'turbine_id', 'operating_regime',
        'wind_speed_ms', 'active_power_kw', 'reference_power_kw',
        'power_deviation_kw', 'is_outlier_iqr',
    ]
    cleaned_df[export_cols].to_csv(cleaned_csv_path, index=False)
    pd.DataFrame(stats['group_comparison']).to_csv(groups_csv_path, index=False)

    payload = {
        'meta': PROJECT_META,
        'cleaning_summary': cleaning_summary,
        'statistics': stats,
        'visualizations': viz_files,
        'execution_time_ms': round(elapsed_ms, 2),
    }
    with open(summary_json_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2, default=str)

    return {
        'cleaned_csv': os.path.basename(cleaned_csv_path),
        'summary_json': os.path.basename(summary_json_path),
        'groups_csv': os.path.basename(groups_csv_path),
    }


def run_full_pipeline(
    data_dir: str,
    outputs_root: str,
    raw_filename: str = 'wind_turbine_scada.csv',
) -> dict[str, Any]:
    """Stages 1-8 coordinator: loads, standardizes, filters, cleans, analyzes, visualizes, and exports."""
    start_perf = time.perf_counter()
    raw_path = ensure_sample_dataset(os.path.join(data_dir, raw_filename))

    raw_df = load_and_verify_dataset(raw_path)
    raw_row_count = int(len(raw_df))

    std_df, conversion_log = standardize_records(raw_df)
    subset_df = filter_turbine_subset(std_df)
    subset_row_count = int(len(subset_df))

    cleaned_df, cleaning_summary = clean_telemetry_data(subset_df)
    stats = compute_statistics(cleaned_df, ddof=PROJECT_META['ddof'])

    static_dir = os.path.join(outputs_root, 'static')
    anim_dir = os.path.join(outputs_root, 'animations')
    tables_dir = os.path.join(outputs_root, 'tables')

    viz_files = generate_visualizations(cleaned_df, static_dir=static_dir, anim_dir=anim_dir)
    elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
    exported_files = export_pipeline_artifacts(
        cleaned_df=cleaned_df,
        cleaning_summary=cleaning_summary,
        stats=stats,
        viz_files=viz_files,
        tables_dir=tables_dir,
        elapsed_ms=elapsed_ms,
    )

    preview_records = cleaned_df[[
        'timestamp', 'turbine_id', 'operating_regime',
        'wind_speed_ms', 'active_power_kw', 'reference_power_kw',
        'power_deviation_kw', 'is_outlier_iqr',
    ]].head(12).to_dict(orient='records')

    return {
        'meta': PROJECT_META,
        'raw_row_count': raw_row_count,
        'subset_row_count': subset_row_count,
        'conversion_log': conversion_log,
        'cleaning_summary': cleaning_summary,
        'statistics': stats,
        'visualizations': viz_files,
        'exported_files': exported_files,
        'preview_rows': preview_records,
        'execution_time_ms': round(elapsed_ms, 2),
    }