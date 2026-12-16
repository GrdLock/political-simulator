import { Construction } from 'lucide-react'
import { PageHeader } from './PageHeader'
import { Card } from './primitives'
import { EmptyState } from './primitives'

/** Rendered by views that have not been built yet. Replace the file src/views/<Name>/index.tsx to build the real view. */
export function ViewPlaceholder({ title, description }: { title: string; description: string }) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <div className="px-5 pt-4">
        <Card>
          <EmptyState icon={<Construction size={26} strokeWidth={1.5} />} title="This view is not built yet" description="The data layer and components it needs are already available. See frontend/README.md." />
        </Card>
      </div>
    </>
  )
}
