from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase, override_settings

from ECHOME.IPFS import FilebaseIPFS, get_timestamp


@override_settings(
    FILEBASE_KEY="test-key",
    FILEBASE_SECRET="test-secret",
    BUCKET_NAME="test-bucket",
)
class FilebaseIPFSTests(SimpleTestCase):
    def test_get_timestamp_format(self):
        ts = get_timestamp()
        self.assertEqual(len(ts), 14)
        self.assertTrue(ts.isdigit())

    @patch("ECHOME.IPFS.boto3.client")
    def test_upload_bytes_and_get_cid_success(self, mock_boto):
        mock_s3 = MagicMock()
        mock_s3.head_object.return_value = {"Metadata": {"Cid": "QmTestCid123456"}}
        mock_boto.return_value = mock_s3

        ipfs = FilebaseIPFS()
        cid = ipfs.upload_and_get_cid(b"encrypted-data", object_name="my-file")

        self.assertEqual(cid, "QmTestCid123456")
        mock_s3.upload_fileobj.assert_called_once()
        mock_s3.head_object.assert_called_once_with(Bucket="test-bucket", Key="my-file")

    @patch("ECHOME.IPFS.boto3.client")
    def test_upload_file_path_success(self, mock_boto):
        mock_s3 = MagicMock()
        mock_s3.head_object.return_value = {"Metadata": {"Cid": "QmPathCid999"}}
        mock_boto.return_value = mock_s3

        ipfs = FilebaseIPFS()
        cid = ipfs.upload_and_get_cid("/tmp/sample.bin", object_name="path-obj")

        self.assertEqual(cid, "QmPathCid999")
        mock_s3.upload_file.assert_called_once()

    @patch("ECHOME.IPFS.boto3.client")
    def test_upload_invalid_type_or_missing_cid_returns_none(self, mock_boto):
        mock_s3 = MagicMock()
        mock_boto.return_value = mock_s3
        ipfs = FilebaseIPFS()

        # Invalid input type (int instead of bytes or str)
        self.assertIsNone(ipfs.upload_and_get_cid(12345))

        # Missing CID in metadata
        mock_s3.head_object.return_value = {"Metadata": {}}
        self.assertIsNone(ipfs.upload_and_get_cid(b"data", object_name="no-cid"))

    @patch("ECHOME.IPFS.boto3.client")
    def test_get_file_by_cid_found_and_not_found(self, mock_boto):
        mock_s3 = MagicMock()
        mock_paginator = MagicMock()
        mock_paginator.paginate.return_value = [{"Contents": [{"Key": "obj1"}]}]
        mock_s3.get_paginator.return_value = mock_paginator
        mock_s3.head_object.return_value = {"Metadata": {"Cid": "QmMatch123"}}
        mock_s3.get_object.return_value = {"Body": MagicMock(read=lambda: b"file-bytes")}
        mock_boto.return_value = mock_s3

        ipfs = FilebaseIPFS()

        # Found
        result = ipfs.get_file_by_cid("QmMatch123")
        self.assertEqual(result, {"bytes": b"file-bytes"})

        # Not found
        self.assertIsNone(ipfs.get_file_by_cid("QmDoesNotExist"))

    @patch("ECHOME.IPFS.boto3.client")
    def test_delete_file_by_cid_found_and_not_found(self, mock_boto):
        mock_s3 = MagicMock()
        mock_paginator = MagicMock()
        mock_paginator.paginate.return_value = [{"Contents": [{"Key": "obj-del"}]}]
        mock_s3.get_paginator.return_value = mock_paginator
        # Note: delete_file_by_cid checks lowercase 'cid' in metadata
        mock_s3.head_object.return_value = {"Metadata": {"cid": "QmDeleteMe123"}}
        mock_boto.return_value = mock_s3

        ipfs = FilebaseIPFS()

        # Found and deleted
        self.assertTrue(ipfs.delete_file_by_cid("QmDeleteMe123"))
        mock_s3.delete_object.assert_called_once_with(Bucket="test-bucket", Key="obj-del")

        # Not found
        self.assertFalse(ipfs.delete_file_by_cid("QmMissing999"))