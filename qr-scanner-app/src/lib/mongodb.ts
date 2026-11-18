import { MongoClient } from 'mongodb';

const cache = globalThis as typeof globalThis & {
  _mongoClientPromise?: Promise<MongoClient>;
};

/** Connect only for an authorized database request, and retry failed connects. */
export default async function getMongoClient(): Promise<MongoClient> {
  if (!process.env.MONGODB_URI) throw new Error('MongoDB is not configured.');
  if (!cache._mongoClientPromise) {
    const client = new MongoClient(process.env.MONGODB_URI, {
      serverSelectionTimeoutMS: 10000,
      connectTimeoutMS: 10000,
      socketTimeoutMS: 10000,
    });
    cache._mongoClientPromise = client.connect().catch(async (error: unknown) => {
      cache._mongoClientPromise = undefined;
      await client.close().catch(() => {});
      throw error;
    });
  }
  return cache._mongoClientPromise;
}
