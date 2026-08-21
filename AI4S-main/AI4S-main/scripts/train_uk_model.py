"""UK Hybrid Carbon Model Training & Validation Pipeline.

Full pipeline:
  1. Load unified dataset (2022-2024)
  2. Run physical model
  3. Build features
  4. Train hybrid model with time-series split
  5. Compare Physical/Statistical-only/Hybrid
  6. Generate validation plots
  7. Save trained model

Time-series split:
  - Train: 2022-01-01 to 2023-12-31 (2 years)
  - Test:  2024-01-01 to 2024-12-31 (1 year)
"""

import logging
import os
import sys

import numpy as np
import pandas as pd

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.engine.uk_physical_models import run_physical_model
from carbon_trust.engine.feature_builder import build_features
from carbon_trust.engine.carbon_corrector import (
    HybridCarbonModel,
    LinearCorrector,
    get_available_features,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def generate_validation_plots(
    df: pd.DataFrame,
    feat: pd.DataFrame,
    model: HybridCarbonModel,
    output_dir: str = "docs/figures",
) -> None:
    """Generate validation plots for the paper."""
    os.makedirs(output_dir, exist_ok=True)

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.style.use("seaborn-v0_8-whitegrid")
    except ImportError:
        logger.warning("matplotlib not available, skipping plots")
        return

    # --- Plot 1: 24h CI curve comparison (typical winter day) ---
    fig, ax = plt.subplots(figsize=(12, 6))

    # Find a good winter day with complete data
    df_winter = df[df["month"].isin([12, 1, 2])]
    if not df_winter.empty:
        # Pick a random winter day
        dates = df_winter["timestamp"].dt.date.unique()
        if len(dates) > 30:
            sample_date = dates[30]  # Jan 31ish
        else:
            sample_date = dates[0]

        mask = df["timestamp"].dt.date == sample_date
        day_data = df[mask].copy()

        if not day_data.empty and "ci_physical" in day_data.columns:
            hours = day_data["hour"] + day_data["timestamp"].dt.minute / 60.0

            ax.plot(hours, day_data["ci_actual"], "k-", linewidth=2, label="NESO Actual", alpha=0.9)

            if "ci_physical" in day_data.columns:
                ax.plot(hours, day_data["ci_physical"], "b--", linewidth=1.5, label="Physical Model", alpha=0.7)

            if "ci_derived" in day_data.columns:
                ax.plot(hours, day_data["ci_derived"], "g:", linewidth=1.5, label="Fuel Mix Derived", alpha=0.7)

            ax.set_xlabel("Hour of Day")
            ax.set_ylabel("Carbon Intensity (g CO₂/kWh)")
            ax.set_title(f"Carbon Intensity Profile — {sample_date} (Winter, Edinburgh)")
            ax.legend()
            ax.set_xlim(0, 24)
            ax.set_xticks(range(0, 25, 2))
            plt.tight_layout()
            plt.savefig(f"{output_dir}/eda_winter_ci_profile.png", dpi=150)
            plt.close()
            logger.info("Saved: eda_winter_ci_profile.png")

    # --- Plot 2: Wind speed vs CI scatter ---
    fig, ax = plt.subplots(figsize=(10, 6))
    valid = df[["WS10M", "ci_actual", "season"]].dropna()
    if not valid.empty:
        seasons = {"winter": "blue", "spring": "green", "summer": "orange", "autumn": "brown"}
        for season, color in seasons.items():
            mask = valid["season"] == season
            if mask.any():
                ax.scatter(
                    valid.loc[mask, "WS10M"],
                    valid.loc[mask, "ci_actual"],
                    c=color, alpha=0.2, s=10, label=season,
                )
        ax.set_xlabel("Wind Speed at 10m (m/s)")
        ax.set_ylabel("Carbon Intensity (g CO₂/kWh)")
        ax.set_title("Wind Speed vs Carbon Intensity (Edinburgh 2022-2024)")
        ax.legend()
        plt.tight_layout()
        plt.savefig(f"{output_dir}/eda_wind_vs_ci.png", dpi=150)
        plt.close()
        logger.info("Saved: eda_wind_vs_ci.png")

    # --- Plot 3: Seasonal CI distribution ---
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    for ax, (season, color) in zip(
        axes.flat,
        [("winter", "blue"), ("spring", "green"), ("summer", "orange"), ("autumn", "brown")]
    ):
        season_ci = df[df["season"] == season]["ci_actual"].dropna()
        if not season_ci.empty:
            ax.hist(season_ci, bins=50, color=color, alpha=0.7, edgecolor="black")
            ax.set_title(f"{season.capitalize()} (n={len(season_ci)})")
            ax.set_xlabel("CI (g CO₂/kWh)")
            ax.set_ylabel("Frequency")
            ax.axvline(season_ci.mean(), color="red", linestyle="--", label=f"Mean={season_ci.mean():.0f}")
            ax.legend()
    plt.suptitle("Carbon Intensity Distribution by Season (Edinburgh 2022-2024)")
    plt.tight_layout()
    plt.savefig(f"{output_dir}/eda_seasonal_ci_distribution.png", dpi=150)
    plt.close()
    logger.info("Saved: eda_seasonal_ci_distribution.png")

    # --- Plot 4: Diurnal CI pattern by season ---
    fig, ax = plt.subplots(figsize=(12, 6))
    for season, color in [("winter", "blue"), ("spring", "green"), ("summer", "orange"), ("autumn", "brown")]:
        season_data = df[df["season"] == season]
        if not season_data.empty:
            hourly_avg = season_data.groupby("hour")["ci_actual"].mean()
            ax.plot(hourly_avg.index, hourly_avg.values, color=color, linewidth=2, label=season)
    ax.set_xlabel("Hour of Day")
    ax.set_ylabel("Mean Carbon Intensity (g CO₂/kWh)")
    ax.set_title("Diurnal Carbon Intensity Pattern by Season (Edinburgh 2022-2024)")
    ax.legend()
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 2))
    plt.tight_layout()
    plt.savefig(f"{output_dir}/eda_diurnal_ci_by_season.png", dpi=150)
    plt.close()
    logger.info("Saved: eda_diurnal_ci_by_season.png")

    # --- Plot 5: Model comparison scatter (Actual vs Predicted) ---
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))

    # Use test portion only
    split_idx = int(len(feat) * 0.8)
    feat_test = feat.iloc[split_idx:].copy()

    # Physical-only
    if "phys_ci" in feat_test.columns and "target_direct" in feat_test.columns:
        valid_phys = feat_test[["target_direct", "phys_ci"]].dropna()
        axes[0].scatter(valid_phys["target_direct"], valid_phys["phys_ci"], alpha=0.2, s=5, c="blue")
        axes[0].plot([0, 350], [0, 350], "r--", linewidth=1)
        mae = np.abs(valid_phys["target_direct"] - valid_phys["phys_ci"]).mean()
        axes[0].set_title(f"Physical-only\nMAE={mae:.1f} g/kWh")
        axes[0].set_xlabel("Actual CI")
        axes[0].set_ylabel("Predicted CI")

    # Hybrid
    ci_corrected = model.predict_corrected_ci(feat_test)
    if "target_direct" in feat_test.columns:
        valid_hybrid = feat_test["target_direct"].values
        mask_valid = ~np.isnan(valid_hybrid) & ~np.isnan(ci_corrected)
        axes[2].scatter(valid_hybrid[mask_valid], ci_corrected[mask_valid], alpha=0.2, s=5, c="green")
        axes[2].plot([0, 350], [0, 350], "r--", linewidth=1)
        mae = np.abs(valid_hybrid[mask_valid] - ci_corrected[mask_valid]).mean()
        axes[2].set_title(f"Hybrid (Physical + Correction)\nMAE={mae:.1f} g/kWh")
        axes[2].set_xlabel("Actual CI")
        axes[2].set_ylabel("Predicted CI")

    # Linear direct
    if "target_direct" in feat_test.columns:
        avail_feat = get_available_features(feat_test)
        if avail_feat:
            from engine.carbon_corrector import LinearCorrector as LC
            # Re-train on train portion for fair comparison
            feat_train = feat.iloc[:split_idx]
            cols = avail_feat + ["target_direct"]
            df_tr = feat_train.dropna(subset=cols)
            df_te = feat_test.dropna(subset=cols)
            if len(df_tr) > 100 and len(df_te) > 10:
                direct = LC(alpha=1.0)
                direct.fit(df_tr[avail_feat].values, df_tr["target_direct"].values, avail_feat)
                y_pred = direct.predict(df_te[avail_feat].values)
                axes[1].scatter(df_te["target_direct"].values, y_pred, alpha=0.2, s=5, c="orange")
                axes[1].plot([0, 350], [0, 350], "r--", linewidth=1)
                mae = np.abs(df_te["target_direct"].values - y_pred).mean()
                axes[1].set_title(f"Statistical-only (Linear)\nMAE={mae:.1f} g/kWh")
                axes[1].set_xlabel("Actual CI")
                axes[1].set_ylabel("Predicted CI")

    plt.suptitle("Model Comparison: Actual vs Predicted Carbon Intensity (Test Set 2024)")
    plt.tight_layout()
    plt.savefig(f"{output_dir}/model_comparison_scatter.png", dpi=150)
    plt.close()
    logger.info("Saved: model_comparison_scatter.png")

    logger.info("All validation plots generated in %s/", output_dir)


def main():
    logger.info("=" * 60)
    logger.info("UK Hybrid Carbon Model — Full Training Pipeline")
    logger.info("=" * 60)

    # Load full dataset
    dataset_path = "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv"
    if not os.path.exists(dataset_path):
        logger.error("Dataset not found: %s", dataset_path)
        logger.error("Run uk_dataset_builder.py first to build the dataset")
        sys.exit(1)

    df = pd.read_csv(dataset_path, parse_dates=["timestamp"])
    logger.info("Loaded dataset: %d records (%s to %s)",
                len(df), df["timestamp"].min(), df["timestamp"].max())

    # Run physical model
    df = run_physical_model(df)

    # Build features
    feat = build_features(df)
    logger.info("Features: %d samples × %d columns", len(feat), len(feat.columns))

    # Time-series split: 2022-2023 train, 2024 test
    # The data is already chronological, so use 80/20 split
    # Or explicitly split by date
    feat["timestamp"] = df["timestamp"]
    train_mask = feat["timestamp"] < "2024-01-01"
    test_mask = feat["timestamp"] >= "2024-01-01"

    feat_train = feat[train_mask].drop(columns=["timestamp"])
    feat_test = feat[test_mask].drop(columns=["timestamp"])

    logger.info("Train: %d samples, Test: %d samples", len(feat_train), len(feat_test))

    # Train Hybrid model
    model = HybridCarbonModel(LinearCorrector(alpha=1.0))

    # Use explicit train/test
    avail_features = get_available_features(feat_train)
    model.feature_names = avail_features

    cols_needed = avail_features + ["target_residual"]
    df_train_clean = feat_train.dropna(subset=cols_needed)
    df_test_clean = feat_test.dropna(subset=cols_needed)

    logger.info("Clean train: %d, Clean test: %d", len(df_train_clean), len(df_test_clean))

    X_train = df_train_clean[avail_features].values
    y_train = df_train_clean["target_residual"].values

    model.corrector.fit(X_train, y_train, avail_features)

    # Evaluate on test set
    X_test = df_test_clean[avail_features].values
    y_test_residual = df_test_clean["target_residual"].values
    y_pred_residual = model.corrector.predict(X_test)

    # Compute corrected CI
    ci_corrected = df_test_clean["phys_ci"].values + y_pred_residual
    ci_actual = df_test_clean["target_direct"].values

    test_mae = np.abs(ci_actual - ci_corrected).mean()
    test_rmse = np.sqrt(np.mean((ci_actual - ci_corrected) ** 2))
    ss_res = np.sum((ci_actual - ci_corrected) ** 2)
    ss_tot = np.sum((ci_actual - np.mean(ci_actual)) ** 2)
    test_r2 = 1 - ss_res / ss_tot
    test_corr = np.corrcoef(ci_actual, ci_corrected)[0, 1]

    # Physical-only baseline on test
    phys_mae = np.abs(ci_actual - df_test_clean["phys_ci"].values).mean()

    print("\n" + "=" * 60)
    print("FINAL MODEL RESULTS (Test Set: 2024)")
    print("=" * 60)
    print(f"  Physical-only MAE:     {phys_mae:.1f} g/kWh")
    print(f"  Hybrid MAE:            {test_mae:.1f} g/kWh")
    print(f"  Hybrid RMSE:           {test_rmse:.1f} g/kWh")
    print(f"  Hybrid R²:             {test_r2:.4f}")
    print(f"  Hybrid Correlation:    {test_corr:.4f}")
    print(f"  Improvement over physical: {(1 - test_mae/phys_mae)*100:.1f}%")
    print(f"  Test samples:          {len(df_test_clean)}")
    print("=" * 60)

    model.train_metrics = {"mae_ci": float(test_mae), "r2": float(test_r2)}
    model.test_metrics = {
        "physical_only_mae": float(phys_mae),
        "hybrid_mae": float(test_mae),
        "hybrid_rmse": float(test_rmse),
        "hybrid_r2": float(test_r2),
        "hybrid_corr": float(test_corr),
        "improvement_pct": float((1 - test_mae/phys_mae) * 100),
        "n_test_samples": len(df_test_clean),
    }

    # Also train without lag features (pure weather-based prediction)
    no_lag_features = [f for f in avail_features
                       if not f.startswith("ci_lag") and not f.startswith("ci_rolling")]
    logger.info("Training weather-only model (no lag features): %d features", len(no_lag_features))

    cols_no_lag = no_lag_features + ["target_residual", "target_direct"]
    df_train_nolag = feat_train.dropna(subset=cols_no_lag)
    df_test_nolag = feat_test.dropna(subset=cols_no_lag)

    model_nolag = LinearCorrector(alpha=1.0)
    model_nolag.fit(
        df_train_nolag[no_lag_features].values,
        df_train_nolag["target_residual"].values,
        no_lag_features,
    )

    y_pred_nolag = model_nolag.predict(df_test_nolag[no_lag_features].values)
    ci_nolag = df_test_nolag["phys_ci"].values + y_pred_nolag
    ci_actual_nolag = df_test_nolag["target_direct"].values
    nolag_mae = np.abs(ci_actual_nolag - ci_nolag).mean()
    nolag_r2 = 1 - np.sum((ci_actual_nolag - ci_nolag)**2) / np.sum((ci_actual_nolag - np.mean(ci_actual_nolag))**2)
    nolag_corr = np.corrcoef(ci_actual_nolag, ci_nolag)[0, 1]

    print(f"\n  Weather-only Hybrid MAE: {nolag_mae:.1f} g/kWh")
    print(f"  Weather-only Hybrid R²:  {nolag_r2:.4f}")
    print(f"  Weather-only Corr:       {nolag_corr:.4f}")

    # Save model
    os.makedirs("models", exist_ok=True)
    model_path = "models/uk_carbon_corrector.json"
    model.save(model_path)
    print(f"\nModel saved to {model_path}")

    # Generate plots
    generate_validation_plots(df, feat, model)
    print("Validation plots saved to docs/figures/")

    # Print feature importance
    if model.corrector.weights is not None:
        importance = pd.DataFrame({
            "feature": model.feature_names,
            "weight": model.corrector.weights,
            "abs_weight": np.abs(model.corrector.weights),
        }).sort_values("abs_weight", ascending=False)
        print("\n=== Feature Importance (Top 10) ===")
        print(importance.head(10).to_string(index=False))


if __name__ == "__main__":
    main()
