from __future__ import annotations

import json
from decimal import Decimal
from typing import Optional

import typer
from rich import print

from papercoin.api import PaperCoin
from papercoin.exceptions import AmbiguousMarketError, PaperCoinError


app = typer.Typer(help="Paper crypto trading CLI")
account_app = typer.Typer(help="Account commands")
market_app = typer.Typer(help="Market commands")
external_app = typer.Typer(help="External details commands")

app.add_typer(account_app, name="account")
app.add_typer(market_app, name="market")
app.add_typer(external_app, name="external")


def _pc(db_path: Optional[str]) -> PaperCoin:
    return PaperCoin(db_path=db_path)


def _decimal_option(value: str) -> Decimal:
    return Decimal(value)


def _render(model) -> None:
    print(json.dumps(model.model_dump(mode="json"), indent=2))


def _run(action):
    try:
        return action()
    except AmbiguousMarketError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message, "candidates": exc.candidates}, indent=2))
        raise typer.Exit(code=2)
    except PaperCoinError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}, indent=2))
        raise typer.Exit(code=1)


@account_app.command("create")
def create_account(
    title: str = typer.Option(...),
    initial_cash: str = typer.Option(..., "--initial-cash"),
    fee_mode: str = typer.Option("none"),
    fee_bps: str = typer.Option("0"),
    slippage_bps: str = typer.Option("0"),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        result = _run(
            lambda: pc.create_account(
                title,
                _decimal_option(initial_cash),
                fee_mode,
                _decimal_option(fee_bps),
                _decimal_option(slippage_bps),
            )
        )
        _render(result)
    finally:
        pc.close()


@account_app.command("delete")
def delete_account(account: str = typer.Option(...), db_path: str | None = typer.Option(None)):
    pc = _pc(db_path)
    try:
        _run(lambda: pc.delete_account(account))
        print(json.dumps({"status": "deleted", "account_id": account}, indent=2))
    finally:
        pc.close()


@account_app.command("get")
def get_account(account: str = typer.Option(...), db_path: str | None = typer.Option(None)):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.get_account(account)))
    finally:
        pc.close()


@account_app.command("value")
def value_account(account: str = typer.Option(...), db_path: str | None = typer.Option(None)):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.get_portfolio_valuation(account)))
    finally:
        pc.close()


@account_app.command("list")
def list_accounts(db_path: str | None = typer.Option(None)):
    pc = _pc(db_path)
    try:
        accounts = _run(lambda: pc.list_accounts())
        print(json.dumps([item.model_dump(mode="json") for item in accounts], indent=2))
    finally:
        pc.close()


@app.command()
def buy(
    account: str = typer.Option(...),
    market: str = typer.Option(...),
    usd: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.buy(account, market, _decimal_option(usd), network)))
    finally:
        pc.close()


@app.command()
def sell(
    account: str = typer.Option(...),
    market: str = typer.Option(...),
    usd: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.sell(account, market, _decimal_option(usd), network)))
    finally:
        pc.close()


@app.command()
def swap(
    account: str = typer.Option(...),
    from_market: str = typer.Option(..., "--from-market"),
    to_market: str = typer.Option(..., "--to-market"),
    usd: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.swap(account, from_market, to_market, _decimal_option(usd), network)))
    finally:
        pc.close()


@market_app.command("resolve")
def resolve_market(
    market: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.resolve_market(market, network)))
    finally:
        pc.close()


@market_app.command("quote")
def quote_market(
    market: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.get_quote(market, network)))
    finally:
        pc.close()


@external_app.command("coin")
def external_coin(
    id: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.get_external_coin(id, network)))
    finally:
        pc.close()


@external_app.command("wallet")
def external_wallet(
    id: str = typer.Option(...),
    network: str | None = typer.Option(None),
    db_path: str | None = typer.Option(None),
):
    pc = _pc(db_path)
    try:
        _render(_run(lambda: pc.get_external_wallet(id, network)))
    finally:
        pc.close()


if __name__ == "__main__":
    app()
