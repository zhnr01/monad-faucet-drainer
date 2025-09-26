from web3 import Web3
import csv
import time
import os
import sys
from eth_account import Account
from decimal import Decimal

RPC_URL = os.getenv("RPC_URL", "https://testnet-rpc.monad.xyz")
w3 = Web3(Web3.HTTPProvider(RPC_URL))

MONAD_TESTNET_CHAIN_ID = 10143
FAUCET_ADDRESS = Web3.to_checksum_address("0xFaucetAddressHere")
FAUCET_ABI = [{"inputs": [], "name": "claim", "outputs": [], "stateMutability": "nonpayable", "type": "function"}]
faucet_contract = w3.eth.contract(address=FAUCET_ADDRESS, abi=FAUCET_ABI)

FUNDER_PRIVATE_KEY = os.getenv("FUNDER_PRIVATE_KEY")
if not FUNDER_PRIVATE_KEY:
    print("FUNDER_PRIVATE_KEY placeholder; set FUNDER_PRIVATE_KEY env var or edit the file.")
FUNDER_ACCOUNT = Account.from_key(FUNDER_PRIVATE_KEY)
FUNDER_ADDRESS = Web3.to_checksum_address(FUNDER_ACCOUNT.address)

CSV_FILE = "funded_accounts.csv"
ALLOW_RUN = False
ALLOW_SWEEP = False
MAX_ACCOUNTS = 20
FUND_AMOUNT = Decimal("0.02")
MIN_FAUCET_BALANCE = Decimal("0.1")
ALLOWED_CHAIN_IDS = {10143}
FUND_GAS_LIMIT = 100_000
CLAIM_GAS_LIMIT = 200_000
SWEEP_GAS_LIMIT = 21_000
WAIT_FOR_RECEIPT = 120
SLEEP = 0.8

def check_safety():
    if not ALLOW_RUN:
        print("ALLOW_RUN is False. No on-chain transactions will be performed.")
        return False
    try:
        chain_id = w3.eth.chain_id
        print(f"Connected chain id: {chain_id}")
        if chain_id not in ALLOWED_CHAIN_IDS:
            print(f"Chain id {chain_id} not allowed: {ALLOWED_CHAIN_IDS}")
            return False
    except Exception as e:
        print("Error reading chain id:", e)
        return False
    return True

def append_csv_row(addr, pk_hex):
    file_exists = os.path.isfile(CSV_FILE)
    with open(CSV_FILE, "a", newline="") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["Address", "PrivateKey"])
        writer.writerow([addr, pk_hex])

def fund_account(to_address, amount_eth):
    nonce = w3.eth.get_transaction_count(FUNDER_ADDRESS)
    value = w3.to_wei(amount_eth, "ether")
    tx = {
        "from": FUNDER_ADDRESS,
        "to": Web3.to_checksum_address(to_address),
        "value": int(value),
        "nonce": nonce,
        "gasPrice": w3.eth.gas_price,
        "chainId": w3.eth.chain_id,
    }
    try:
        tx["gas"] = w3.eth.estimate_gas(tx)
    except Exception:
        tx["gas"] = FUND_GAS_LIMIT
    signed = w3.eth.account.sign_transaction(tx, FUNDER_PRIVATE_KEY)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(f"  Funding tx: {w3.to_hex(tx_hash)}")
    return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=WAIT_FOR_RECEIPT)

def call_claim(from_address, from_private_key):
    nonce = w3.eth.get_transaction_count(from_address)
    txn = faucet_contract.functions.claim().build_transaction({
        "from": from_address,
        "nonce": nonce,
        "gasPrice": w3.eth.gas_price,
        "chainId": w3.eth.chain_id,
    })
    try:
        txn["gas"] = w3.eth.estimate_gas(txn)
    except Exception:
        txn["gas"] = CLAIM_GAS_LIMIT
    signed = w3.eth.account.sign_transaction(txn, from_private_key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(f"  Claim tx: {w3.to_hex(tx_hash)}")
    return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=WAIT_FOR_RECEIPT)

def sweep_account(address, private_key, target=FUNDER_ADDRESS):
    balance = w3.eth.get_balance(address)
    if balance == 0:
        return None
    gas_price = w3.eth.gas_price
    fee = gas_price * SWEEP_GAS_LIMIT
    if balance <= fee:
        print(f"  {address} balance <= gas fee; skipping sweep.")
        return None
    value = balance - fee
    nonce = w3.eth.get_transaction_count(address)
    tx = {
        "from": address,
        "to": Web3.to_checksum_address(target),
        "value": int(value),
        "gas": SWEEP_GAS_LIMIT,
        "gasPrice": gas_price,
        "nonce": nonce,
        "chainId": w3.eth.chain_id,
    }
    signed = w3.eth.account.sign_transaction(tx, private_key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(f"  Sweep tx: {w3.to_hex(tx_hash)}")
    return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=WAIT_FOR_RECEIPT)

def run():
    print("Starting harness (Monad testnet).")
    if not check_safety():
        print("Aborting due to safety checks.")
        return

    faucet_bal = w3.eth.get_balance(FAUCET_ADDRESS)
    print("Faucet balance:", w3.from_wei(faucet_bal, "ether"), "MON")

    if Decimal(w3.from_wei(faucet_bal, "ether")) < MIN_FAUCET_BALANCE:
        print("Faucet balance below minimum; aborting.")
        return

    created = []
    for i in range(MAX_ACCOUNTS):
        faucet_bal = w3.eth.get_balance(FAUCET_ADDRESS)
        if Decimal(w3.from_wei(faucet_bal, "ether")) < MIN_FAUCET_BALANCE:
            print("Faucet low; stopping.")
            break

        acct = Account.create()
        addr = Web3.to_checksum_address(acct.address)
        pk_hex = acct.key.hex()
        print(f"\n[{i+1}] Created account {addr}")

        try:
            r = fund_account(addr, FUND_AMOUNT)
            print("  Fund status:", r.status)
        except Exception as e:
            print("  Funding failed:", e)
            continue

        time.sleep(SLEEP)
        bal = w3.eth.get_balance(addr)
        print("  Balance after fund:", w3.from_wei(bal, "ether"), "MON")

        append_csv_row(addr, pk_hex)
        created.append((addr, pk_hex))

        try:
            rcpt = call_claim(addr, pk_hex)
            print("  Claim status:", rcpt.status)
        except Exception as e:
            print("  Claim failed:", e)
            continue

        time.sleep(SLEEP)
        final_bal = w3.eth.get_balance(addr)
        print("  Balance after claim:", w3.from_wei(final_bal, "ether"), "MON")

    if ALLOW_SWEEP and created:
        print("\nSweeping created accounts back to funder...")
        for addr, pk in created:
            try:
                r = sweep_account(addr, pk)
                if r:
                    print("  Sweep status:", r.status)
            except Exception as e:
                print("  Sweep failed:", e)
                continue

    print("Harness finished. CSV:", CSV_FILE)

if __name__ == "__main__":
    print("Funder:", FUNDER_ADDRESS)
    print("Faucet:", FAUCET_ADDRESS)
    print("RPC:", RPC_URL)
    print("Monad Testnet chain id:", MONAD_TESTNET_CHAIN_ID)
    if not ALLOW_RUN:
        print("ALLOW_RUN is False. Edit file to set ALLOW_RUN = True ONLY if you own the faucet and funder.")
    run()
