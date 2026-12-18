# Seeded evaluation repository

`evaluation/seeded_repo/` is a small, never-executed Python app with known defects. Every true defect is
listed in `ground_truth.csv` (25 rows: 4 injections, 2 hard-coded secrets, 1 insecure deserialisation,
1 weak crypto, 1 vulnerable dependency, 5 bugs, 1 error-handling defect, 10 code smells).

It also contains **decoys** – constructs that static tools flag but that are not real issues. They are not
in the ground truth, so reporting them counts as a false positive. The Code Validation Agent is expected to
reject them:

| Decoy | Why it is not a real issue |
|---|---|
| `app/db/users.py:26` f-string SQL | Only the module constant `USERS_TABLE` is interpolated (no user data) |
| `app/utils/serialization.py:15` MD5 | `usedforsecurity=False`, used as a cache key |
| `app/utils/tips.py:8` `random.choice` | Picks a UI tip; not a security use |
| `tests/test_users.py:4` password literal | Test fixture value, not shipped |

Matching rule used by `evaluation/evaluate.py`: same file, line within ±3, and the same category.
Do not scan repositories you do not own or have permission to test.
