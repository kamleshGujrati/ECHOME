from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase, override_settings
from web3.exceptions import TimeExhausted

from ECHOME.BLOCK_CHAIN import ChainContract


@override_settings(
    RPC_ENDPOINT="https://fake-rpc.local",
    PRIVATE_KEY="0x" + "1" * 64,
    WALLET_ADDRESS="0x0000000000000000000000000000000000000001",
    CONTRACT_ADDRESS="0x0000000000000000000000000000000000000002",
)
class ChainContractTests(SimpleTestCase):
    def _create_mocked_contract(self, mock_web3_cls):
        """Creates a ChainContract with Web3 fully mocked."""
        mock_web3_cls.to_checksum_address.return_value = (
            "0x0000000000000000000000000000000000000002"
        )
        mock_w3 = MagicMock()
        mock_w3.is_connected.return_value = True
        mock_w3.eth.block_number = 42
        mock_w3.eth.chain_id = 11155111
        mock_w3.eth.gas_price = 1000
        mock_w3.eth.get_transaction_count.return_value = 1
        mock_w3.to_hex.return_value = "0xdeadbeef"
        mock_web3_cls.return_value = mock_w3

        chain = ChainContract()
        return chain, mock_w3

    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_byte_and_string_conversion_helpers(self, mock_web3_cls):
        chain, _ = self._create_mocked_contract(mock_web3_cls)

        self.assertEqual(chain.convertion2byte("hello"), b"hello")
        self.assertEqual(chain.convertion2byte(b"hello"), b"hello")
        self.assertEqual(chain.convert2str(b"hello"), "hello")
        self.assertEqual(chain.convert2str("hello"), "hello")

    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_store_data_success(self, mock_web3_cls):
        chain, mock_w3 = self._create_mocked_contract(mock_web3_cls)
        mock_w3.eth.send_raw_transaction.return_value = b"\xde\xad\xbe\xef"
        mock_w3.eth.get_transaction.return_value = {"input": "0x1234"}
        chain.contract.decode_function_input.return_value = ("store", {"cid": b"QmCid1234567"})

        tx_hash = chain.store_data("QmCid1234567", 3600)

        self.assertEqual(tx_hash, "0xdeadbeef")
        mock_w3.eth.send_raw_transaction.assert_called_once()
        mock_w3.eth.wait_for_transaction_receipt.assert_called_once()

    @patch("ECHOME.BLOCK_CHAIN.time.sleep")
    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_store_data_timeout_and_retry_failure(self, mock_web3_cls, mock_sleep):
        chain, mock_w3 = self._create_mocked_contract(mock_web3_cls)

        # Timeout returns None after sleeping
        mock_w3.eth.wait_for_transaction_receipt.side_effect = TimeExhausted("timed out")
        self.assertIsNone(chain.store_data("QmTimeoutCid", 60))
        mock_sleep.assert_called_once_with(120)

        # Generic failure when retry already used returns None
        mock_w3.eth.wait_for_transaction_receipt.side_effect = RuntimeError("rpc error")
        self.assertIsNone(chain.store_data_to_blockchain("QmFailCid", 60, done_retry=True))

    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_get_expired_data_calls_delete_for_each_cid(self, mock_web3_cls):
        chain, _ = self._create_mocked_contract(mock_web3_cls)
        chain.contract.functions.getExpired.return_value.call.return_value = [
            b"QmExpired1111",
            b"QmExpired2222",
        ]

        with patch.object(chain, "deleteExpired") as mock_delete:
            result = chain.get_expired_data()

        self.assertEqual(result["count"], 2)
        self.assertEqual(len(result["cids"]), 2)
        self.assertEqual(mock_delete.call_count, 2)

    @patch("ECHOME.BLOCK_CHAIN.time.sleep")
    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_get_expired_data_error_returns_empty_dict(self, mock_web3_cls, mock_sleep):
        chain, _ = self._create_mocked_contract(mock_web3_cls)
        chain.contract.functions.getExpired.return_value.call.side_effect = RuntimeError("fail")

        result = chain.get_expired_data()
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["cids"], [])

    @patch("ECHOME.BLOCK_CHAIN.Web3")
    def test_delete_expired_success_and_none_input(self, mock_web3_cls):
        chain, mock_w3 = self._create_mocked_contract(mock_web3_cls)

        # None input returns None without sending tx
        self.assertIsNone(chain.deleteExpired(None))

        # Valid CID returns receipt
        mock_w3.eth.wait_for_transaction_receipt.return_value = {"status": 1}
        receipt = chain.deleteExpired(b"QmExpired123")
        self.assertEqual(receipt, {"status": 1})