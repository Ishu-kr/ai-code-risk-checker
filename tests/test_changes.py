import pytest

from riskcheck.changes import FileChange, UnreadableDiff, combine_commits, read_diff

DIFF = """diff --git a/shop/cart.py b/shop/cart.py
index 111..222 100644
--- a/shop/cart.py
+++ b/shop/cart.py
@@ -10,2 +10,3 @@ def total(items):
     result = 0
-    return result
+    for item in items:
+        result += item.price
diff --git a/shop/new.py b/shop/new.py
new file mode 100644
index 000..333
--- /dev/null
+++ b/shop/new.py
@@ -0,0 +1,2 @@
+import os
+print(os.name)
"""


def test_reads_files_lines_and_line_numbers():
    edited, new = read_diff(DIFF).files
    assert (edited.path, edited.status, edited.removed) == ("shop/cart.py", "modified", ["    return result"])
    assert edited.added == ["    for item in items:", "        result += item.price"]
    assert edited.added_line_numbers == [11, 12]
    assert (new.path, new.status, new.added_count) == ("shop/new.py", "added", 2)


@pytest.mark.parametrize("text", ["", "hello there"])
def test_unreadable_diffs_give_a_clear_error(text):
    with pytest.raises(UnreadableDiff):
        read_diff(text)


def test_lines_added_then_removed_between_commits_cancel_out():
    first = FileChange("a.py", "added", ["keep", "mistake"], [])
    second = FileChange("a.py", "modified", ["better"], ["mistake"])
    combined = combine_commits([first, second])
    assert (combined.status, combined.added, combined.removed) == ("added", ["keep", "better"], [])


def test_files_without_text_keep_their_size():
    hidden = FileChange("big.py", "modified", [], [], [], 5000, 10)
    small = FileChange("big.py", "modified", ["x = 1"], [])
    assert combine_commits([hidden, small]).added_count == 5001


def test_a_pasted_diff_that_lost_its_last_blank_line_still_works():
    pasted = """diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,4 +1,5 @@
 import os

+x = 1
 print(os.name)"""
    (file,) = read_diff(pasted).files
    assert (file.added, file.removed, file.added_line_numbers) == (["x = 1"], [], [3])


def test_removed_lines_that_look_like_headers_are_not_new_files():
    diff = "--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1,1 @@\n--- old note\n select 1;\n"
    (file,) = read_diff(diff).files
    assert file.removed == ["-- old note"]
