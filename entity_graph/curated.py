"""Dated, reviewed named business relationships with explicit legal limits."""
from .production import *


def main():
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    microsoft=stable_id('ent','LEI','INR2EJN1ERAN0W5ZP974')
    openai=stable_id('ent','issuer-disclosed-organization','OpenAI-in-Microsoft-partnership')
    existing={r['entity_id'] for _,r in store.records('entity')}
    if openai in existing:store.close();return
    dates=[('ms_openai_20230123','2023-01-24T12:00:00Z'),('ms_openai_20250121','2025-01-22T12:00:00Z'),('ms_openai_20251028','2025-10-29T12:00:00Z'),('ms_openai_20260427','2026-04-28T12:00:00Z')]
    p=provenance(*[dates[0][0],'issuer_disclosure',dates[0][1],'article-main-text'])
    e=make_entity(openai,'OpenAI',p,description='OpenAI is the organization named in Microsoft partnership announcements. This group-level node does not resolve the specific OpenAI contracting legal entity or the later corporate restructuring. No equity percentage, voting percentage or ultimate controller is asserted.')
    with store.transaction():store.append('entity',e)
    descriptions={
      'cloud_provider_to':[
        'Azure cloud provision to OpenAI research, products and API services; the 2023 announcement describes exclusivity. Legal contracting subsidiary and start of original agreement unresolved.',
        'Azure provides OpenAI cloud capacity; OpenAI API exclusivity continues, while new capacity changes to a right of first refusal and additional research/training capacity is permitted. This is not universal cloud exclusivity.',
        'OpenAI contracted to purchase an incremental USD 250 billion of Azure services. Microsoft no longer has a compute-provider right of first refusal. API exclusivity continues until AGI subject to independent verification, with US-government national-security exceptions; non-API products may be served on any cloud. Contractual commitment is not realized revenue.',
        'Microsoft remains primary cloud partner. OpenAI may serve all products on any cloud. Azure-first provision is conditional on Microsoft supporting the required capabilities.'],
      'investor_in':[
        'Microsoft announces a multiyear, multibillion investment in OpenAI. Exact amount, instrument, legal recipient, ownership, voting and control percentages unresolved.',
        'Microsoft is reaffirmed as a major investor in OpenAI. Ownership percentage, voting percentage and ultimate control unresolved.',
        'Microsoft reports an investment in OpenAI Group PBC following recapitalization, approximately USD 135 billion and roughly 27 percent on an as-converted diluted basis inclusive of all owners. This is not a direct registered-equity, voting or control percentage. This group-level graph node does not collapse the PBC and Foundation into one legal entity.',
        'Microsoft is described as a major shareholder in OpenAI. This report does not specify the legal recipient, equity percentage or voting rights.'],
      'licensor_to':[
        None,
        'OpenAI IP rights, including model and infrastructure IP, for Microsoft products including Copilot; the announcement describes contractual elements continuing through 2030. This is not ownership of OpenAI.',
        'Model and product IP rights extend through 2032, including post-AGI models with safety guardrails. Research IP rights end at verified AGI or 2030, whichever is earlier; consumer hardware is excluded. These licensing categories and durations are distinct.',
        'Microsoft license to OpenAI model and product IP is non-exclusive and runs through 2032. Exclusivity and license duration have changed; exact legal counterparties unresolved.']}
    previous={}
    with store.transaction():
        for index,(key,known) in enumerate(dates):
            for typ,descs in descriptions.items():
                if descs[index] is None:continue
                p=provenance(key,'issuer_disclosure',known,'article-main-text')
                # Resolved Microsoft identity was publicly attested by the retained
                # GLEIF baseline later than the first announcement.
                record_known=max(known,'2023-12-31T23:59:59.999999Z')
                rid=stable_id('rel','ms-openai-contract-lineage',typ)
                r=base_record('relationship',rid,p)
                r['temporal']['known_from']=record_known
                r.update(relationship_id=rid,source_entity_id=openai if typ=='licensor_to' else microsoft,target_entity_id=microsoft if typ=='licensor_to' else openai,relationship_type=typ,scope={'description':descs[index],'products':['Azure'] if typ=='cloud_provider_to' else ['OpenAI partnership']})
                if typ in previous:r['supersedes_record_id']=previous[typ]['record_id']
                r['record_id']=record_id('relationship',r);store.append('relationship',r);previous[typ]=r
    store.close()


if __name__=='__main__':main()
