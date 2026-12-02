use serde_json::Value;

#[derive(Debug, Clone, PartialEq)]
pub struct ImportedQuestion {
    pub source_id: String,
    pub source_path: String,
    pub row_index: usize,
    pub payload: Value,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InputFileSummary {
    pub source_path: String,
    pub row_count: usize,
    pub sha256: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct QuestionImportBatch {
    pub questions: Vec<ImportedQuestion>,
    pub inputs: Vec<InputFileSummary>,
    pub duplicate_count: usize,
    pub overridden_count: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum DuplicatePolicy {
    #[default]
    RejectConflictingRevisions,
    LaterInputWins,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ImportError {
    pub source_path: String,
    pub row_index: Option<usize>,
    pub message: String,
}

impl std::fmt::Display for ImportError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self.row_index {
            Some(index) => write!(
                f,
                "{} row {}: {}",
                self.source_path,
                index + 1,
                self.message
            ),
            None => write!(f, "{}: {}", self.source_path, self.message),
        }
    }
}

impl std::error::Error for ImportError {}
