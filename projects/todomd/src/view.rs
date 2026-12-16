use std::{cmp::Ordering, collections::BTreeMap};

use anyhow::{Result, bail};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};

use crate::{
    dates::DateContext,
    model::{Priority, Task, TaskId, TaskState},
};

pub(crate) const MAX_HEADING_DEPTH: usize = 6;

#[derive(Clone, Copy, Debug, Deserialize, Eq, Ord, PartialEq, PartialOrd, Serialize, ValueEnum)]
#[serde(rename_all = "kebab-case")]
pub enum GroupKey {
    List,
    Completed,
    Deferred,
    Priority,
    Due,
    DueWindow,
    Start,
    Categories,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, Ord, PartialEq, PartialOrd, Serialize, ValueEnum)]
#[serde(rename_all = "kebab-case")]
pub enum SortKey {
    List,
    Completed,
    CompletedAt,
    CreatedAt,
    ModifiedAt,
    Deferred,
    Manual,
    Due,
    DueWindow,
    Smart,
    Start,
    Priority,
    Summary,
    Description,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct View {
    pub group_by: Vec<GroupKey>,
    pub sort_by: Vec<SortKey>,
}

impl Default for View {
    fn default() -> Self {
        Self {
            group_by: vec![GroupKey::List],
            sort_by: vec![SortKey::Completed, SortKey::Priority, SortKey::Summary],
        }
    }
}

impl View {
    pub fn validate(&self, name: &str) -> Result<()> {
        validate_unique(&format!("{name}.group_by"), &self.group_by, true)?;
        if self.group_by.len() > MAX_HEADING_DEPTH {
            bail!("{name}.group_by exceeds Markdown's {MAX_HEADING_DEPTH} heading levels");
        }
        validate_unique(&format!("{name}.sort_by"), &self.sort_by, false)
    }
}

fn validate_unique<T: Ord>(name: &str, keys: &[T], empty_allowed: bool) -> Result<()> {
    if !empty_allowed && keys.is_empty() {
        bail!("{name} must contain at least one key");
    }
    if keys.windows(2).count() > 0 {
        let mut sorted = keys.iter().collect::<Vec<_>>();
        sorted.sort_unstable();
        if sorted.windows(2).any(|pair| pair[0] == pair[1]) {
            bail!("{name} must not contain duplicate keys");
        }
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
enum DueWindow {
    Overdue,
    Today,
    Tomorrow,
    NextSevenDays,
    Later,
    Undated,
}

#[derive(Clone, Debug, Eq, PartialEq)]
enum GroupValue {
    List(usize, String),
    Completed(bool),
    Deferred(bool),
    Priority(Priority),
    Due(Option<String>),
    DueWindow(DueWindow),
    Start(Option<String>),
    Categories(Vec<String>),
}

impl GroupValue {
    fn label(&self) -> String {
        match self {
            Self::List(_, name) => name.clone(),
            Self::Completed(false) => "Incomplete".into(),
            Self::Completed(true) => "Completed".into(),
            Self::Deferred(false) => "Current".into(),
            Self::Deferred(true) => "Deferred".into(),
            Self::Priority(Priority::High) => "High priority".into(),
            Self::Priority(Priority::Medium) => "Medium priority".into(),
            Self::Priority(Priority::Low) => "Low priority".into(),
            Self::Priority(Priority::None) => "No priority".into(),
            Self::Due(Some(value)) => value.clone(),
            Self::Due(None) | Self::DueWindow(DueWindow::Undated) => "No due date".into(),
            Self::DueWindow(DueWindow::Overdue) => "Overdue".into(),
            Self::DueWindow(DueWindow::Today) => "Today".into(),
            Self::DueWindow(DueWindow::Tomorrow) => "Tomorrow".into(),
            Self::DueWindow(DueWindow::NextSevenDays) => "Next 7 days".into(),
            Self::DueWindow(DueWindow::Later) => "Later".into(),
            Self::Start(Some(value)) => value.clone(),
            Self::Start(None) => "No start date".into(),
            Self::Categories(categories) if categories.is_empty() => "No categories".into(),
            Self::Categories(categories) => format!(
                "[{}]",
                categories
                    .iter()
                    .map(|category| {
                        if category.contains(char::is_whitespace)
                            || category.contains([',', '[', ']', '"'])
                        {
                            format!("\"{}\"", category.replace('"', "\"\""))
                        } else {
                            category.clone()
                        }
                    })
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
        }
    }
}

#[derive(Clone, Debug)]
pub struct ProjectedTask<'a> {
    pub task: &'a Task,
    pub depth: usize,
}

#[derive(Clone, Debug)]
pub struct ProjectedTree<'a> {
    pub headings: Vec<String>,
    pub list_name: &'a str,
    pub tasks: Vec<ProjectedTask<'a>>,
}

pub fn project<'a>(
    state: &'a TaskState,
    view: &View,
    context: &DateContext,
) -> Vec<ProjectedTree<'a>> {
    let list_order = state
        .lists
        .iter()
        .enumerate()
        .map(|(index, list)| (list.name.as_str(), index))
        .collect::<BTreeMap<_, _>>();
    let source_order = state
        .lists
        .iter()
        .flat_map(|list| &list.tasks)
        .enumerate()
        .map(|(index, task)| (task.id.clone(), index))
        .collect::<BTreeMap<_, _>>();
    let task_list_order = state
        .lists
        .iter()
        .enumerate()
        .flat_map(|(index, list)| list.tasks.iter().map(move |task| (task.id.clone(), index)))
        .collect::<BTreeMap<_, _>>();
    let compare_tasks = |left: &&Task, right: &&Task| {
        task_order(
            left,
            right,
            &view.sort_by,
            &source_order,
            &task_list_order,
            context,
        )
    };
    let mut trees = Vec::new();

    for list in &state.lists {
        let mut children: BTreeMap<Option<TaskId>, Vec<&Task>> = BTreeMap::new();
        for task in &list.tasks {
            children.entry(task.parent.clone()).or_default().push(task);
        }
        for siblings in children.values_mut() {
            siblings.sort_by(compare_tasks);
        }
        for &root in children.get(&None).into_iter().flatten() {
            let group = view
                .group_by
                .iter()
                .map(|key| group_value(*key, root, &list.name, &list_order, context))
                .collect::<Vec<_>>();
            let mut tasks = Vec::new();
            append_tree(root, 0, &children, &mut tasks);
            trees.push((group, root, list.name.as_str(), tasks));
        }
    }

    trees.sort_by(|(left_group, left, _, _), (right_group, right, _, _)| {
        group_order(left_group, right_group, &view.group_by)
            .then_with(|| compare_tasks(left, right))
    });
    trees
        .into_iter()
        .map(|(group, _, list_name, tasks)| ProjectedTree {
            headings: group.into_iter().map(|value| value.label()).collect(),
            list_name,
            tasks,
        })
        .collect()
}

fn append_tree<'a>(
    task: &'a Task,
    depth: usize,
    children: &BTreeMap<Option<TaskId>, Vec<&'a Task>>,
    output: &mut Vec<ProjectedTask<'a>>,
) {
    output.push(ProjectedTask { task, depth });
    for &child in children.get(&Some(task.id.clone())).into_iter().flatten() {
        append_tree(child, depth + 1, children, output);
    }
}

fn is_deferred(task: &Task, context: &DateContext) -> bool {
    task.start
        .as_ref()
        .is_some_and(|start| start.is_future(context))
}

fn due_window(task: &Task, context: &DateContext) -> DueWindow {
    let Some(due) = &task.due else {
        return DueWindow::Undated;
    };
    match due.days_from_today(context) {
        ..0 => DueWindow::Overdue,
        0 => DueWindow::Today,
        1 => DueWindow::Tomorrow,
        2..=7 => DueWindow::NextSevenDays,
        _ => DueWindow::Later,
    }
}

fn group_value(
    key: GroupKey,
    task: &Task,
    list_name: &str,
    list_order: &BTreeMap<&str, usize>,
    context: &DateContext,
) -> GroupValue {
    match key {
        GroupKey::List => GroupValue::List(list_order[list_name], list_name.to_owned()),
        GroupKey::Completed => GroupValue::Completed(task.completed),
        GroupKey::Deferred => GroupValue::Deferred(is_deferred(task, context)),
        GroupKey::Priority => GroupValue::Priority(task.priority),
        GroupKey::Due => GroupValue::Due(task.due.as_ref().map(|value| value.canonical())),
        GroupKey::DueWindow => GroupValue::DueWindow(due_window(task, context)),
        GroupKey::Start => GroupValue::Start(task.start.as_ref().map(|value| value.canonical())),
        GroupKey::Categories => GroupValue::Categories(task.categories.clone()),
    }
}

fn group_order(left: &[GroupValue], right: &[GroupValue], keys: &[GroupKey]) -> Ordering {
    for ((left, right), key) in left.iter().zip(right).zip(keys) {
        let ordering = match (key, left, right) {
            (GroupKey::List, GroupValue::List(left, _), GroupValue::List(right, _)) => {
                left.cmp(right)
            }
            (GroupKey::Completed, GroupValue::Completed(left), GroupValue::Completed(right))
            | (GroupKey::Deferred, GroupValue::Deferred(left), GroupValue::Deferred(right)) => {
                left.cmp(right)
            }
            (GroupKey::Priority, GroupValue::Priority(left), GroupValue::Priority(right)) => {
                right.cmp(left)
            }
            (GroupKey::DueWindow, GroupValue::DueWindow(left), GroupValue::DueWindow(right)) => {
                left.cmp(right)
            }
            (GroupKey::Due, GroupValue::Due(left), GroupValue::Due(right))
            | (GroupKey::Start, GroupValue::Start(left), GroupValue::Start(right)) => {
                compare_optional_canonical_dates(left.as_deref(), right.as_deref())
            }
            (GroupKey::Categories, GroupValue::Categories(left), GroupValue::Categories(right)) => {
                compare_optional(
                    (!left.is_empty()).then_some(left),
                    (!right.is_empty()).then_some(right),
                )
            }
            _ => unreachable!("group value matches its key"),
        };
        if ordering != Ordering::Equal {
            return ordering;
        }
    }
    Ordering::Equal
}

fn task_order(
    left: &Task,
    right: &Task,
    sort_keys: &[SortKey],
    source_order: &BTreeMap<TaskId, usize>,
    task_list_order: &BTreeMap<TaskId, usize>,
    context: &DateContext,
) -> Ordering {
    for key in sort_keys {
        let ordering = match key {
            SortKey::List => task_list_order[&left.id].cmp(&task_list_order[&right.id]),
            SortKey::Completed => left.completed.cmp(&right.completed),
            SortKey::CompletedAt => right.completed_at.cmp(&left.completed_at),
            SortKey::CreatedAt => right.created_at.cmp(&left.created_at),
            SortKey::ModifiedAt => right.modified_at.cmp(&left.modified_at),
            SortKey::Deferred => is_deferred(left, context).cmp(&is_deferred(right, context)),
            SortKey::Manual => source_order[&left.id].cmp(&source_order[&right.id]),
            SortKey::Due => compare_date_values(left.due.as_ref(), right.due.as_ref()),
            SortKey::DueWindow => due_window(left, context).cmp(&due_window(right, context)),
            SortKey::Smart => match (smart_due_score(left), smart_due_score(right)) {
                (None, None) => right.priority.cmp(&left.priority),
                (left, right) => compare_optional(left, right),
            },
            SortKey::Start => compare_date_values(left.start.as_ref(), right.start.as_ref()),
            SortKey::Priority => right.priority.cmp(&left.priority),
            SortKey::Summary => left
                .summary
                .to_lowercase()
                .cmp(&right.summary.to_lowercase()),
            SortKey::Description => compare_optional(
                left.description.as_deref().map(str::to_lowercase),
                right.description.as_deref().map(str::to_lowercase),
            ),
        };
        if ordering != Ordering::Equal {
            return ordering;
        }
    }
    left.id.cmp(&right.id)
}

fn smart_due_score(task: &Task) -> Option<i64> {
    // A full two-day gap still favors the earlier deadline.
    const PRIORITY_STEP_MS: i64 = 2 * 24 * 60 * 60 * 1000 - 1;
    task.due
        .as_ref()
        .map(|due| due.local_sort_millis() - PRIORITY_STEP_MS * task.priority as i64)
}

fn compare_date_values(
    left: Option<&crate::dates::DateValue>,
    right: Option<&crate::dates::DateValue>,
) -> Ordering {
    let left = left.map(|value| value.canonical());
    let right = right.map(|value| value.canonical());
    compare_optional_canonical_dates(left.as_deref(), right.as_deref())
}

fn compare_optional_canonical_dates(left: Option<&str>, right: Option<&str>) -> Ordering {
    match (left, right) {
        (Some(left), Some(right)) => compare_canonical_dates(left, right),
        (Some(_), None) => Ordering::Less,
        (None, Some(_)) => Ordering::Greater,
        (None, None) => Ordering::Equal,
    }
}

fn compare_canonical_dates(left: &str, right: &str) -> Ordering {
    left[..10]
        .cmp(&right[..10])
        // Within one day, a specific time is more immediate than an all-day
        // value and therefore sorts first.
        .then_with(|| (left.len() == 10).cmp(&(right.len() == 10)))
        .then_with(|| left.cmp(right))
}

fn compare_optional<T: Ord>(left: Option<T>, right: Option<T>) -> Ordering {
    match (left, right) {
        (Some(left), Some(right)) => left.cmp(&right),
        (Some(_), None) => Ordering::Less,
        (None, Some(_)) => Ordering::Greater,
        (None, None) => Ordering::Equal,
    }
}

#[cfg(test)]
mod tests {
    use chrono::{TimeZone, Utc};

    use super::*;
    use crate::{
        dates::parse_markdown_at,
        model::{TaskList, TaskState},
    };

    fn context() -> DateContext {
        DateContext::in_timezone(
            "Etc/UTC",
            Utc.with_ymd_and_hms(2026, 9, 22, 12, 0, 0).unwrap(),
        )
        .unwrap()
    }

    fn date(value: &str) -> crate::dates::DateValue {
        parse_markdown_at(value, &context()).unwrap()
    }

    fn task(id: &str, summary: &str, parent: Option<&str>) -> Task {
        Task {
            id: TaskId::new(id),
            summary: summary.into(),
            description: None,
            completed: false,
            completed_at: None,
            created_at: None,
            modified_at: None,
            priority: Priority::None,
            categories: Vec::new(),
            parent: parent.map(TaskId::new),
            start: None,
            due: None,
        }
    }

    #[test]
    fn groups_root_trees_and_sorts_descendants() {
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks: vec![
                    task("root-b", "Beta", None),
                    task("child-b", "Zulu", Some("root-b")),
                    task("child-a", "Alpha", Some("root-b")),
                    task("root-a", "Alpha", None),
                ],
            }],
        };

        let projected = project(&state, &View::default(), &context());

        assert_eq!(projected.len(), 2);
        assert_eq!(projected[0].tasks[0].task.id.as_str(), "root-a");
        assert_eq!(projected[1].tasks[0].task.id.as_str(), "root-b");
        assert_eq!(projected[1].tasks[1].task.id.as_str(), "child-a");
        assert_eq!(projected[1].tasks[2].task.id.as_str(), "child-b");
        assert_eq!(projected[1].tasks[1].depth, 1);
    }

    #[test]
    fn rejects_more_groupings_than_markdown_heading_levels() {
        let mut view = View {
            group_by: GroupKey::value_variants().to_vec(),
            ..View::default()
        };
        assert!(view.validate("nested").is_err());
        view.group_by.truncate(MAX_HEADING_DEPTH);
        view.validate("nested").unwrap();
    }

    #[test]
    fn deferred_groups_by_root_and_sorts_siblings_by_their_own_start() {
        let tasks = [
            ("later", None, Some("2026-09-23")),
            ("now", None, None),
            ("a", Some("now"), Some("2026-09-22 12:01")),
            ("c", Some("now"), Some("2026-09-22 12:00")),
            ("b", Some("now"), None),
        ]
        .into_iter()
        .map(|(id, parent, start)| Task {
            start: start.map(date),
            ..task(id, id, parent)
        })
        .collect();
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks,
            }],
        };
        let view = View {
            group_by: vec![GroupKey::Deferred],
            sort_by: vec![SortKey::Deferred, SortKey::Summary],
        };

        let trees = project(&state, &view, &context());
        assert_eq!(trees[0].headings, ["Current"]);
        assert_eq!(trees[1].headings, ["Deferred"]);
        let ids: Vec<_> = trees[0]
            .tasks
            .iter()
            .map(|item| item.task.id.as_str())
            .collect();
        assert_eq!(ids, ["now", "b", "c", "a"]);
    }

    #[test]
    fn due_windows_use_local_days_and_leave_ties_to_later_keys() {
        let now = DateContext::in_timezone(
            "America/Sao_Paulo",
            Utc.with_ymd_and_hms(2026, 9, 23, 2, 0, 0).unwrap(),
        )
        .unwrap();
        let cases = [
            ("overdue", Some("2026-09-21"), "Overdue"),
            ("late tonight", Some("2026-09-23T02:59:00Z"), "Today"),
            ("this morning", Some("2026-09-22 12:00"), "Today"),
            ("tomorrow", Some("2026-09-23"), "Tomorrow"),
            ("seven days", Some("2026-09-29"), "Next 7 days"),
            ("two days", Some("2026-09-24"), "Next 7 days"),
            ("eight days", Some("2026-09-30"), "Later"),
            ("undated", None, "No due date"),
        ];
        let tasks = cases
            .into_iter()
            .rev()
            .map(|(id, due, _)| Task {
                due: due.map(date),
                ..task(id, id, None)
            })
            .collect();
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks,
            }],
        };
        let grouped = View {
            group_by: vec![GroupKey::DueWindow],
            sort_by: vec![SortKey::Summary],
        };
        let flat = View {
            group_by: vec![],
            sort_by: vec![SortKey::DueWindow, SortKey::Summary],
        };

        let groups = project(&state, &grouped, &now);
        let sorted = project(&state, &flat, &now);
        for (index, (id, _, label)) in cases.into_iter().enumerate() {
            assert_eq!(groups[index].headings, [label]);
            assert_eq!(groups[index].tasks[0].task.id.as_str(), id);
            assert_eq!(sorted[index].tasks[0].task.id.as_str(), id);
        }
    }

    #[test]
    fn sorts_and_groups_timed_values_before_all_day_values_on_the_same_date() {
        let mut all_day = task("all-day", "All day", None);
        all_day.due = Some(date("2026-09-22"));
        let mut timed = task("timed", "Timed", None);
        timed.due = Some(date("2026-09-22 14:00"));
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks: vec![all_day, timed],
            }],
        };
        let grouped = View {
            group_by: vec![GroupKey::Due],
            sort_by: vec![SortKey::Due],
        };

        let projected = project(&state, &grouped, &context());

        assert_eq!(projected[0].headings, ["2026-09-22 14:00"]);
        assert_eq!(projected[0].tasks[0].task.id.as_str(), "timed");
        assert_eq!(projected[1].headings, ["2026-09-22"]);
        assert_eq!(projected[1].tasks[0].task.id.as_str(), "all-day");

        let flat = View {
            group_by: Vec::new(),
            sort_by: vec![SortKey::Due],
        };
        let projected = project(&state, &flat, &context());
        assert_eq!(projected[0].tasks[0].task.id.as_str(), "timed");
        assert_eq!(projected[1].tasks[0].task.id.as_str(), "all-day");
    }

    #[test]
    fn smart_sort_trades_due_date_against_priority_and_leaves_ties_to_later_keys() {
        let tasks = [
            ("undated-low", "Alpha", None, Priority::Low),
            ("undated-high", "Zulu", None, Priority::High),
            (
                "one-day-later",
                "Zulu",
                Some("2026-09-23"),
                Priority::Medium,
            ),
            (
                "two-days-later",
                "Alpha",
                Some("2026-09-24"),
                Priority::Medium,
            ),
            ("z", "Alpha", Some("2026-09-22"), Priority::Low),
            ("a", "Zulu", Some("2026-09-22"), Priority::Low),
            ("timed", "Zulu", Some("2026-09-22 14:00"), Priority::Low),
        ]
        .into_iter()
        .map(|(id, summary, due, priority)| Task {
            due: due.map(date),
            priority,
            ..task(id, summary, None)
        })
        .collect();
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks,
            }],
        };
        let view = View {
            group_by: vec![],
            sort_by: vec![SortKey::Smart, SortKey::Summary],
        };
        let ids: Vec<_> = project(&state, &view, &context())
            .into_iter()
            .map(|tree| tree.tasks[0].task.id.as_str())
            .collect();
        assert_eq!(
            ids,
            [
                "one-day-later",
                "timed",
                "z",
                "a",
                "two-days-later",
                "undated-high",
                "undated-low"
            ]
        );
    }

    #[test]
    fn sorts_descriptions_case_insensitively_with_missing_last() {
        let tasks = [
            ("a", "Zulu", None),
            ("b", "Beta", Some("alpha")),
            ("c", "Alpha", Some("ALPHA")),
            ("d", "Delta", None),
            ("e", "Echo", Some("Bravo")),
        ]
        .into_iter()
        .map(|(id, summary, description)| Task {
            description: description.map(str::to_owned),
            ..task(id, summary, None)
        })
        .collect();
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks,
            }],
        };
        let view = View {
            group_by: vec![],
            sort_by: vec![SortKey::Description, SortKey::Summary],
        };
        let ids: Vec<_> = project(&state, &view, &context())
            .into_iter()
            .map(|tree| tree.tasks[0].task.id.as_str())
            .collect();
        assert_eq!(ids, ["c", "b", "e", "d", "a"]);
    }

    #[test]
    fn sorts_roots_by_selected_list_order() {
        let state = TaskState {
            lists: vec![
                TaskList {
                    name: "Personal".into(),
                    tasks: vec![task("personal", "Zulu", None)],
                },
                TaskList {
                    name: "Work".into(),
                    tasks: vec![task("work", "Alpha", None)],
                },
            ],
        };
        let view = View {
            group_by: Vec::new(),
            sort_by: vec![SortKey::Priority, SortKey::List, SortKey::Summary],
        };

        let projected = project(&state, &view, &context());

        assert_eq!(projected[0].list_name, "Personal");
        assert_eq!(projected[1].list_name, "Work");
    }

    #[test]
    fn category_sets_are_single_group_values() {
        let mut categorized = task("a", "Alpha", None);
        categorized.categories = vec!["Home".into(), "Quick Win".into()];
        let state = TaskState {
            lists: vec![TaskList {
                name: "Work".into(),
                tasks: vec![categorized],
            }],
        };
        let view = View {
            group_by: vec![GroupKey::Categories],
            sort_by: vec![SortKey::Summary],
        };

        assert_eq!(
            project(&state, &view, &context())[0].headings,
            ["[Home, \"Quick Win\"]"]
        );
    }
}
