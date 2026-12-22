# -*- coding: utf-8 -*-
###############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    This program is under the terms of the Odoo Proprietary License v1.0(OPL-1)
#    It is forbidden to publish, distribute, sublicense, or sell copies of the
#    Software or modified copies of the Software.
#
#    THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
#    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
#    FITNESS FOR A PARTICULAR PURPOSE AND NON INFRINGEMENT. IN NO EVENT SHALL
#    THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,DAMAGES OR OTHER
#    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,ARISING
#    FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
#    DEALINGS IN THE SOFTWARE.
#
###############################################################################
"""Turn Odoo's PINT AE XML into the 'ublDto' JSON of /invoice/send-document-async-json."""
import json
from pathlib import Path

from lxml import etree

# Field names and list/object shape of EVATRA's UBLDto, taken from its public API spec.
SCHEMA = json.loads((Path(__file__).parent / 'ubl_dto_schema.json').read_text())

# The DTO has no credit note root, so credit note tags map to their invoice equivalents.
CREDIT_NOTE_TAGS = {
    'CreditNoteLine': 'InvoiceLine',
    'CreditedQuantity': 'InvoicedQuantity',
    'CreditNoteTypeCode': 'InvoiceTypeCode',
}


def xml_to_ubl_dto(xml_content):
    """Return (ubl_dto, skipped) where skipped lists XML paths the DTO cannot hold."""
    skipped = []
    dto = _convert(etree.fromstring(xml_content), 'UBLDto', '', skipped)
    return dto, skipped


def _convert(element, dto_name, path, skipped):
    fields = SCHEMA[dto_name]
    result = {}
    for child in element.iterchildren(tag=etree.Element):
        tag = etree.QName(child).localname
        tag = CREDIT_NOTE_TAGS.get(tag, tag)
        child_path = f"{path}/{tag}"
        if tag not in fields:
            skipped.append(child_path)
            continue
        child_dto, is_list = fields[tag]
        if len(child):
            value = _convert(child, child_dto, child_path, skipped)
        else:
            value = {'Value': (child.text or '').strip()}
            value.update({k: v for k, v in child.attrib.items() if k in SCHEMA.get(child_dto, {})})
        if is_list:
            result.setdefault(tag, []).append(value)
        else:
            result[tag] = value
    return result
