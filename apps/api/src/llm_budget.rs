//! LLM 每日花费上限。按 UTC 自然日累计 `LLM_*` 调用的估算花费，超过上限后当天拒绝新请求。
//! 计数写入数据卷上的 JSON 文件，重启后保留；文件损坏或缺失时从 0 开始并记日志。

use std::{
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
};

use chrono::{NaiveDate, Utc};
use serde::{Deserialize, Serialize};

use crate::error::{AppError, AppResult};

#[derive(Debug, Clone)]
pub struct LlmBudgetConfig {
    /// 每日上限（美元）。0 表示不限。
    pub daily_usd: f64,
    pub input_usd_per_million: f64,
    pub output_usd_per_million: f64,
    pub state_path: PathBuf,
}

impl Default for LlmBudgetConfig {
    fn default() -> Self {
        Self {
            daily_usd: 0.0,
            input_usd_per_million: 0.0,
            output_usd_per_million: 0.0,
            state_path: PathBuf::from("./data/llm_budget.json"),
        }
    }
}

impl LlmBudgetConfig {
    pub fn cost_usd(&self, input_tokens: u64, output_tokens: u64) -> f64 {
        (input_tokens as f64 * self.input_usd_per_million
            + output_tokens as f64 * self.output_usd_per_million)
            / 1_000_000.0
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct BudgetState {
    pub day: Option<NaiveDate>,
    pub spent_usd: f64,
    pub requests: u64,
    pub input_tokens: u64,
    pub output_tokens: u64,
}

impl BudgetState {
    fn roll(&mut self, today: NaiveDate) {
        if self.day != Some(today) {
            *self = BudgetState {
                day: Some(today),
                ..BudgetState::default()
            };
        }
    }
}

struct Tracker {
    loaded_from: Option<PathBuf>,
    state: BudgetState,
}

fn tracker() -> &'static Mutex<Tracker> {
    static TRACKER: OnceLock<Mutex<Tracker>> = OnceLock::new();
    TRACKER.get_or_init(|| {
        Mutex::new(Tracker {
            loaded_from: None,
            state: BudgetState::default(),
        })
    })
}

fn load(path: &Path) -> BudgetState {
    match std::fs::read(path) {
        Ok(bytes) => serde_json::from_slice(&bytes).unwrap_or_else(|error| {
            tracing::warn!(%error, path = %path.display(), "LLM 额度文件无法解析，从 0 开始");
            BudgetState::default()
        }),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => BudgetState::default(),
        Err(error) => {
            tracing::warn!(%error, path = %path.display(), "LLM 额度文件读取失败，从 0 开始");
            BudgetState::default()
        }
    }
}

fn persist(path: &Path, state: &BudgetState) {
    let tmp = path.with_extension("json.tmp");
    let result = serde_json::to_vec(state)
        .map_err(std::io::Error::other)
        .and_then(|bytes| {
            if let Some(parent) = path.parent() {
                std::fs::create_dir_all(parent)?;
            }
            std::fs::write(&tmp, bytes)?;
            std::fs::rename(&tmp, path)
        });
    if let Err(error) = result {
        tracing::warn!(%error, path = %path.display(), "LLM 额度文件写入失败");
    }
}

fn with_state<R>(config: &LlmBudgetConfig, f: impl FnOnce(&mut BudgetState) -> R) -> R {
    let mut guard = tracker()
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if guard.loaded_from.as_deref() != Some(config.state_path.as_path()) {
        guard.state = load(&config.state_path);
        guard.loaded_from = Some(config.state_path.clone());
    }
    guard.state.roll(Utc::now().date_naive());
    f(&mut guard.state)
}

/// 请求前调用。今日花费已达上限时返回 `RateLimited`，调用方按“稍后再试”处理。
pub fn check(config: &LlmBudgetConfig) -> AppResult<()> {
    if config.daily_usd <= 0.0 {
        return Ok(());
    }
    with_state(config, |state| exceeded(config, state))
}

fn exceeded(config: &LlmBudgetConfig, state: &BudgetState) -> AppResult<()> {
    if config.daily_usd > 0.0 && state.spent_usd >= config.daily_usd {
        return Err(AppError::RateLimited(format!(
            "LLM 今日额度已用完（${:.2} / ${:.2}，UTC 零点重置）",
            state.spent_usd, config.daily_usd
        )));
    }
    Ok(())
}

/// 成功响应后调用。输出 token 含思考 token（total − prompt）。
pub fn record(config: &LlmBudgetConfig, input_tokens: u64, output_tokens: u64) {
    let cost = config.cost_usd(input_tokens, output_tokens);
    let snapshot = with_state(config, |state| {
        state.spent_usd += cost;
        state.requests += 1;
        state.input_tokens += input_tokens;
        state.output_tokens += output_tokens;
        state.clone()
    });
    persist(&config.state_path, &snapshot);
}

/// 当前计数，供状态接口和日志使用。
pub fn snapshot(config: &LlmBudgetConfig) -> BudgetState {
    with_state(config, |state| state.clone())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cost_counts_input_and_output_prices() {
        let config = LlmBudgetConfig {
            input_usd_per_million: 1.5,
            output_usd_per_million: 7.5,
            ..LlmBudgetConfig::default()
        };
        let cost = config.cost_usd(1_000_000, 200_000);
        assert!((cost - 3.0).abs() < 1e-9);
    }

    #[test]
    fn exceeded_budget_is_rate_limited_and_new_day_resets() {
        let config = LlmBudgetConfig {
            daily_usd: 1.0,
            ..LlmBudgetConfig::default()
        };
        let yesterday = Utc::now().date_naive().pred_opt().unwrap();
        let mut state = BudgetState {
            day: Some(yesterday),
            spent_usd: 5.0,
            ..BudgetState::default()
        };
        assert!(matches!(
            exceeded(&config, &state),
            Err(AppError::RateLimited(_))
        ));
        state.roll(Utc::now().date_naive());
        assert_eq!(state.spent_usd, 0.0);
        assert!(exceeded(&config, &state).is_ok());
    }

    #[test]
    fn spend_persists_across_reload() {
        let dir = std::env::temp_dir().join(format!("llm-budget-{}", uuid::Uuid::new_v4()));
        let path = dir.join("budget.json");
        let state = BudgetState {
            day: Some(Utc::now().date_naive()),
            spent_usd: 2.5,
            requests: 3,
            input_tokens: 10,
            output_tokens: 20,
        };
        persist(&path, &state);
        assert_eq!(load(&path), state);
        std::fs::remove_dir_all(dir).ok();
    }
}
