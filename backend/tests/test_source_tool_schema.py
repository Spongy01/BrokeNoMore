"""add_transaction's `source` lists the user's own accounts.
Run from backend/: python -m unittest tests.test_source_tool_schema -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from datetime import date

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_sources_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="false",
    JWT_SECRET="t" * 48,
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from database import async_session_maker, init_db  # noqa: E402
from demo.seed import seed_demo_data  # noqa: E402
from schemas import TransactionCreate  # noqa: E402
from services.transaction_service import TransactionService  # noqa: E402
from tools import TOOL_DEFINITIONS, load_user_sources, tool_definitions_for  # noqa: E402


def _source_field(defs):
    tool = next(t for t in defs if t["name"] == "add_transaction")
    return tool["parameters"]["properties"]["source"]


def _rows(user_id, sources):
    return [
        TransactionCreate(
            user_id=user_id, amount="5.00", transaction_type="debit", category="Shopping",
            description=f"t{i}", date=date(2026, 12, 1), source=src,
        )
        for i, src in enumerate(sources)
    ]


class SourceToolSchemaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await init_db()

    async def _schema_for(self, user_id):
        return tool_definitions_for(await load_user_sources(user_id))

    async def test_seeded_demo_user_lists_demo_accounts_not_chase(self):
        async with async_session_maker() as s:
            await seed_demo_data(s, "demo-user", date(2026, 12, 13))
        field = _source_field(await self._schema_for("demo-user"))
        self.assertIn("Demo Checking", field["description"])
        self.assertIn("Demo Credit Card", field["description"])
        self.assertNotIn("Chase", field["description"])
        self.assertNotIn("enum", field)
        self.assertIn("Only use a different name if the user clearly names an account", field["description"])

    async def test_user_without_transactions_gets_the_plain_description(self):
        field = _source_field(await self._schema_for("nobody"))
        self.assertEqual(field["description"], "Optional account name the money moved through.")
        self.assertNotIn("enum", field)

    async def test_many_and_long_names_are_capped(self):
        long_name = "L" * 200
        names = [f"Account {i:02d}" for i in range(24)] + [long_name]  # 25 sources
        async with async_session_maker() as s:
            await TransactionService().bulk_create(s, _rows("busy", names))
        field = _source_field(await self._schema_for("busy"))
        listed = field["description"].split("written exactly: ")[1].split(". Only use")[0].split(", ")
        self.assertEqual(len(listed), 20)
        self.assertTrue(all(len(n) <= 40 for n in listed))
        self.assertNotIn("L" * 41, field["description"])

    async def test_long_name_is_cut_to_40_characters(self):
        async with async_session_maker() as s:
            await TransactionService().bulk_create(s, _rows("longname", ["L" * 200, " Odd\n  Name\t "]))
        listed = await load_user_sources("longname")
        self.assertIn("L" * 40, listed)
        self.assertIn("Odd Name", listed)

    async def test_other_tools_and_the_shared_list_are_untouched(self):
        before = repr(TOOL_DEFINITIONS)
        async with async_session_maker() as s:
            await TransactionService().bulk_create(s, _rows("other", ["Cash"]))
        defs = await self._schema_for("other")
        self.assertEqual(repr(TOOL_DEFINITIONS), before)  # no leakage between users
        for mine, shared in zip(defs, TOOL_DEFINITIONS):
            if mine["name"] != "add_transaction":
                self.assertEqual(mine, shared)
        self.assertEqual([t["name"] for t in defs], [t["name"] for t in TOOL_DEFINITIONS])

    async def test_users_only_see_their_own_accounts(self):
        async with async_session_maker() as s:
            await TransactionService().bulk_create(s, _rows("alice", ["Alice Bank"]))
            await TransactionService().bulk_create(s, _rows("bob", ["Bob Card"]))
        self.assertEqual(await load_user_sources("alice"), ["Alice Bank"])


if __name__ == "__main__":
    unittest.main()
